import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from preempttrace.cli import main
from preempttrace.models import InputError, load_trace
from preempttrace.replay import shift_stop

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "examples" / "traces"
CONTRACT = ROOT / "examples" / "contracts" / "default.json"


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue()

    def check(self, trace, output=None):
        arguments = ["check", str(trace), "--contract", str(CONTRACT), "--format", "json"]
        if output:
            arguments.extend(["--output", str(output)])
        return self.run_cli(arguments)

    def test_good_exits_zero_and_bad_exits_one(self):
        good_code, good_output, _ = self.check(TRACES / "good.jsonl")
        self.assertEqual(good_code, 0)
        self.assertTrue(json.loads(good_output)["passed"])
        bad_code, bad_output, _ = self.check(TRACES / "bad.jsonl")
        self.assertEqual(bad_code, 1)
        self.assertEqual(len(json.loads(bad_output)["violations"]), 4)

    def test_shift_command_then_check_produces_action_after_stop(self):
        shifted_path = self.directory / "shifted.jsonl"
        code, output, error = self.run_cli([
            "shift", str(TRACES / "shiftable.jsonl"), "--event-id", "stop-shift",
            "--delta-ms", "-150", "--output-trace", str(shifted_path),
        ])
        self.assertEqual((code, error), (0, ""))
        self.assertIn("Schedule-only replay", output)
        check_code, report, _ = self.check(shifted_path)
        self.assertEqual(check_code, 1)
        self.assertEqual(json.loads(report)["violation_counts"]["ACTION_AFTER_STOP"], 1)

    def test_diff_cli_blocks_only_new_violations(self):
        good_path = self.directory / "good.json"
        bad_path = self.directory / "bad.json"
        self.assertEqual(self.check(TRACES / "good.jsonl", good_path)[0], 0)
        self.assertEqual(self.check(TRACES / "bad.jsonl", bad_path)[0], 1)
        code, output, _ = self.run_cli([
            "diff", str(good_path), str(bad_path), "--format", "json"
        ])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output)["summary"]["new_violation_count"], 4)
        code, output, _ = self.run_cli([
            "diff", str(bad_path), str(bad_path), "--format", "json"
        ])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(output)["passed"])

    def test_sarif_output_is_structured_and_deterministic(self):
        arguments = [
            "check", str(TRACES / "bad.jsonl"), "--contract", str(CONTRACT), "--format", "sarif"
        ]
        first_code, first_output, _ = self.run_cli(arguments)
        second_code, second_output, _ = self.run_cli(arguments)
        self.assertEqual(first_code, 1)
        self.assertEqual(second_code, 1)
        self.assertEqual(first_output, second_output)
        document = json.loads(first_output)
        self.assertEqual(document["version"], "2.1.0")
        run = document["runs"][0]
        self.assertEqual(len(run["tool"]["driver"]["rules"]), 6)
        self.assertEqual(len(run["results"]), 4)
        self.assertEqual(run["results"][0]["locations"][0]["logicalLocations"][0]["name"], "action-stale")
        self.assertIn("evidence", run["results"][0]["properties"])

    def test_malformed_input_exits_two(self):
        path = self.directory / "broken.jsonl"
        path.write_text("{broken}\n", encoding="utf-8")
        code, _, error = self.check(path)
        self.assertEqual(code, 2)
        self.assertIn("error:", error)

    def test_shift_rejects_non_stop_and_stably_sorts_changed_schedule(self):
        events = load_trace(TRACES / "shiftable.jsonl")
        with self.assertRaisesRegex(InputError, "not a stop"):
            shift_stop(events, "action-shift", -10)
        shifted = shift_stop(events, "stop-shift", 200)
        times = [item.t_ms for item in shifted]
        self.assertEqual(times, sorted(times))
        self.assertEqual(next(item.t_ms for item in shifted if item.event_id == "stop-shift"), 500)

    def test_shift_rejects_schedule_that_breaks_explicit_stop_references(self):
        path = self.directory / "explicit.jsonl"
        path.write_text(
            '{"event_id":"obs","type":"observation","seq":1,"t_ms":0}\n'
            '{"event_id":"stop","type":"interrupt","kind":"stop","t_ms":100}\n'
            '{"event_id":"ack","type":"stop_ack","stop_id":"stop","t_ms":120}\n'
            '{"event_id":"resume","type":"resume","stop_id":"stop","t_ms":140}\n'
            '{"event_id":"out","type":"outcome","success":true,"t_ms":150}\n',
            encoding="utf-8",
        )
        output_path = self.directory / "should-not-exist.jsonl"
        code, _, error = self.run_cli([
            "shift", str(path), "--event-id", "stop", "--delta-ms", "50",
            "--output-trace", str(output_path),
        ])
        self.assertEqual(code, 2)
        self.assertIn("precedes stop", error)
        self.assertFalse(output_path.exists())

    def test_missing_shift_id_exits_two(self):
        code, _, error = self.run_cli([
            "shift", str(TRACES / "shiftable.jsonl"), "--event-id", "missing",
            "--delta-ms", "1", "--output-trace", str(self.directory / "unused.jsonl"),
        ])
        self.assertEqual(code, 2)
        self.assertIn("No event", error)


if __name__ == "__main__":
    unittest.main()
