import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from preempttrace.cli import main
from preempttrace.generator import SCENARIOS, generate_cases
from preempttrace.models import (
    Contract,
    canonical_trace_text,
    load_contract,
    load_trace,
)
from preempttrace.report import build_report

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_RULES = {
    "clean": {},
    "confirmed-high": {},
    "stale": {"STALE_OBSERVATION": 1},
    "after-stop": {"ACTION_AFTER_STOP": 1},
    "unconfirmed": {"UNCONFIRMED_RISK": 1},
    "late-ack": {"STOP_ACK_LATE": 1},
    "missing-ack": {"STOP_ACK_MISSING": 1},
    "missing-outcome": {"OUTCOME_MISSING": 1},
    "nested-clean": {},
    "nested-violation": {"ACTION_AFTER_STOP": 1},
}


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.contract = load_contract(ROOT / "examples" / "contracts" / "default.json")

    def test_all_scenarios_match_actual_rules_including_zero_boundaries(self):
        contracts = [self.contract, Contract("1.0", "zero", 0, 0, True)]
        for contract in contracts:
            cases = generate_cases(contract, seed=42, count=32)
            self.assertEqual({case.scenario for case in cases}, set(SCENARIOS))
            for case in cases:
                with self.subTest(contract=contract.name, scenario=case.scenario, file=case.filename):
                    report = build_report(case.events, contract)
                    self.assertEqual(report["violation_counts"], case.evaluation.violation_counts)
                    nonzero = {key: value for key, value in report["violation_counts"].items() if value}
                    self.assertEqual(nonzero, EXPECTED_RULES[case.scenario])
                    self.assertTrue(report["trace"]["metadata"]["source"].startswith("synthetic-generator:"))

    def test_generation_is_reproducible(self):
        first = generate_cases(self.contract, seed=-7, count=16)
        second = generate_cases(self.contract, seed=-7, count=16)
        self.assertEqual(
            [case.manifest_entry() for case in first],
            [case.manifest_entry() for case in second],
        )
        self.assertEqual(
            [canonical_trace_text(case.events) for case in first],
            [canonical_trace_text(case.events) for case in second],
        )

    def test_cli_suite_round_trip_against_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "suite"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main([
                    "generate", "--contract", str(ROOT / "examples" / "contracts" / "default.json"),
                    "--seed", "42", "--count", "16", "--output-dir", str(output),
                ])
            self.assertEqual((code, stderr.getvalue()), (0, ""))
            manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["cases"]), 16)
            for entry in manifest["cases"]:
                events = load_trace(output / entry["trace"])
                report = build_report(events, self.contract)
                self.assertEqual(report["violation_counts"], entry["expected_violation_counts"])
                self.assertEqual(report["passed"], entry["passed"])

    def test_invalid_count_is_an_input_error(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = main([
                "generate", "--contract", str(ROOT / "examples" / "contracts" / "default.json"),
                "--seed", "1", "--count", "0", "--output-dir", "unused",
            ])
        self.assertEqual(code, 2)
        self.assertIn("count must be", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
