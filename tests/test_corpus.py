import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from preempttrace.cli import main
from preempttrace.corpus import verify_manifest
from preempttrace.generator import generate_cases, write_generated_suite
from preempttrace.models import InputError, load_contract

ROOT = Path(__file__).resolve().parents[1]


class CorpusTests(unittest.TestCase):
    def setUp(self):
        self.contract = load_contract(ROOT / "examples" / "contracts" / "default.json")
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        cases = generate_cases(self.contract, seed=42, count=16)
        write_generated_suite(cases, self.contract, 42, self.directory)
        self.manifest_path = self.directory / "manifest.json"

    def tearDown(self):
        self.temp.cleanup()

    def manifest(self):
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def save_manifest(self, manifest):
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def run_cli(self, arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue()

    def arguments(self, output_format="text"):
        return [
            "verify", str(self.manifest_path), "--contract",
            str(ROOT / "examples" / "contracts" / "default.json"),
            "--format", output_format,
        ]

    def test_generated_corpus_passes_and_is_deterministic(self):
        first = verify_manifest(self.manifest_path, self.contract)
        second = verify_manifest(self.manifest_path, self.contract)
        self.assertEqual(first, second)
        self.assertTrue(first["passed"])
        self.assertEqual(first["summary"]["case_count"], 16)
        self.assertEqual(first["summary"]["failed_case_count"], 0)

    def test_verify_cli_json_and_output_file(self):
        output = self.directory / "verification.json"
        code, stdout, stderr = self.run_cli(self.arguments("json") + ["--output", str(output)])
        self.assertEqual((code, stderr), (0, ""))
        result = json.loads(stdout)
        self.assertTrue(result["passed"])
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), result)

    def test_changed_trace_is_reported_as_behavior_regression(self):
        manifest = self.manifest()
        entry = next(case for case in manifest["cases"] if case["passed"])
        trace_path = self.directory / entry["trace"]
        lines = [line for line in trace_path.read_text(encoding="utf-8").splitlines() if '"outcome"' not in line]
        trace_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = verify_manifest(self.manifest_path, self.contract)
        self.assertFalse(result["passed"])
        self.assertEqual(result["summary"]["failed_case_count"], 1)
        changed = next(case for case in result["cases"] if not case["passed"])
        self.assertTrue(any(item["field"] == "passed" for item in changed["mismatches"]))
        code, stdout, _ = self.run_cli(self.arguments())
        self.assertEqual(code, 1)
        self.assertIn("OUTCOME_MISSING", stdout)

    def test_require_reviewed_rejects_engine_generated_expectations(self):
        result = verify_manifest(self.manifest_path, self.contract, require_reviewed=True)
        self.assertFalse(result["passed"])
        self.assertTrue(result["review_required"])
        self.assertEqual(result["summary"]["unreviewed_case_count"], 16)
        self.assertEqual(result["summary"]["failed_case_count"], 16)
        self.assertEqual(result["cases"][0]["mismatches"][0]["field"], "review.status")
        code, stdout, _ = self.run_cli(self.arguments() + ["--require-reviewed"])
        self.assertEqual(code, 1)
        self.assertIn("review.status", stdout)

    def test_approved_reviews_pass_strict_gate_deterministically(self):
        manifest = self.manifest()
        for case in manifest["cases"]:
            case["review"] = {"status": "approved", "reviewer": "synthetic-reviewer"}
        self.save_manifest(manifest)
        first = verify_manifest(self.manifest_path, self.contract, require_reviewed=True)
        second = verify_manifest(self.manifest_path, self.contract, require_reviewed=True)
        self.assertEqual(first, second)
        self.assertTrue(first["passed"])
        self.assertEqual(first["summary"]["unreviewed_case_count"], 0)
        code, stdout, _ = self.run_cli(self.arguments("json") + ["--require-reviewed"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(stdout)["passed"])

    def test_approved_review_requires_reviewer(self):
        manifest = self.manifest()
        manifest["cases"][0]["review"] = {"status": "approved"}
        self.save_manifest(manifest)
        with self.assertRaisesRegex(InputError, "requires a reviewer"):
            verify_manifest(self.manifest_path, self.contract, require_reviewed=True)
        code, _, error = self.run_cli(self.arguments() + ["--require-reviewed"])
        self.assertEqual(code, 2)
        self.assertIn("requires a reviewer", error)

    def test_trace_path_cannot_escape_manifest_directory(self):
        manifest = self.manifest()
        manifest["cases"][0]["trace"] = "../outside.jsonl"
        self.save_manifest(manifest)
        with self.assertRaisesRegex(InputError, "escapes"):
            verify_manifest(self.manifest_path, self.contract)
        code, _, error = self.run_cli(self.arguments())
        self.assertEqual(code, 2)
        self.assertIn("escapes", error)
        for invalid_path in (str(self.directory / "absolute.jsonl"), "C:outside.jsonl"):
            with self.subTest(invalid_path=invalid_path):
                manifest["cases"][0]["trace"] = invalid_path
                self.save_manifest(manifest)
                with self.assertRaisesRegex(InputError, "relative path"):
                    verify_manifest(self.manifest_path, self.contract)

    def test_manifest_contract_is_bound_to_supplied_contract(self):
        manifest = self.manifest()
        manifest["contract"]["max_observation_age_ms"] = 999
        self.save_manifest(manifest)
        with self.assertRaisesRegex(InputError, "does not match"):
            verify_manifest(self.manifest_path, self.contract)
        code, _, error = self.run_cli(self.arguments())
        self.assertEqual(code, 2)
        self.assertIn("does not match", error)

    def test_manifest_requires_contract_object(self):
        manifest = self.manifest()
        del manifest["contract"]
        self.save_manifest(manifest)
        with self.assertRaisesRegex(InputError, "requires a contract object"):
            verify_manifest(self.manifest_path, self.contract)
        code, _, error = self.run_cli(self.arguments())
        self.assertEqual(code, 2)
        self.assertIn("requires a contract object", error)

    def test_manifest_requires_complete_rule_counts(self):
        manifest = self.manifest()
        del manifest["cases"][0]["expected_violation_counts"]["STALE_OBSERVATION"]
        self.save_manifest(manifest)
        with self.assertRaisesRegex(InputError, "every rule"):
            verify_manifest(self.manifest_path, self.contract)


if __name__ == "__main__":
    unittest.main()
