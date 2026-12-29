import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from preempttrace.cli import main
from preempttrace.models import Event, InputError, load_contract, load_trace
from preempttrace.probe import (
    MAX_PROBE_SAMPLES,
    probe_stop,
    render_probe_json,
    render_probe_text,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "examples" / "contracts" / "default.json"
SHIFTABLE = ROOT / "examples" / "traces" / "shiftable.jsonl"


def event(event_id, event_type, t_ms, **fields):
    data = {"event_id": event_id, "type": event_type, "t_ms": t_ms, **fields}
    return Event(event_id, event_type, t_ms, data, 1)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.contract = load_contract(CONTRACT)
        self.events = load_trace(SHIFTABLE)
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

    def test_sweep_reports_boundary_and_added_violations(self):
        result = probe_stop(self.events, self.contract, "stop-shift", -300, 0, 50)
        self.assertFalse(result["passed"])
        self.assertEqual(
            result["summary"],
            {
                "sample_count": 7,
                "passing_sample_count": 3,
                "failing_sample_count": 4,
                "first_failing_delta_ms": -300,
                "first_failing_stop_t_ms": 0,
            },
        )
        self.assertEqual(
            [sample["delta_ms"] for sample in result["samples"]],
            [-300, -250, -200, -150, -100, -50, 0],
        )
        first = result["samples"][0]
        self.assertFalse(first["passed"])
        self.assertEqual(first["violation_counts"]["ACTION_AFTER_STOP"], 1)
        self.assertEqual(first["violation_counts"]["STOP_ACK_LATE"], 1)
        self.assertEqual(
            {item["rule_id"] for item in first["new_violations"]},
            {"ACTION_AFTER_STOP", "STOP_ACK_LATE"},
        )
        at_boundary = result["samples"][3]
        self.assertFalse(at_boundary["passed"])
        self.assertEqual(at_boundary["violation_counts"]["STOP_ACK_LATE"], 0)
        self.assertEqual(
            [item["rule_id"] for item in at_boundary["new_violations"]],
            ["ACTION_AFTER_STOP"],
        )
        self.assertTrue(result["samples"][4]["passed"])
        self.assertEqual(result["samples"][4]["new_violations"], [])
        self.assertEqual(result["samples"][4]["resolved_violations"], [])

    def test_passing_grid_exits_zero_and_is_deterministic(self):
        result = probe_stop(self.events, self.contract, "stop-shift", 0, 50, 50)
        self.assertTrue(result["passed"])
        self.assertEqual(result["summary"]["passing_sample_count"], 2)
        self.assertEqual(result["summary"]["failing_sample_count"], 0)
        self.assertIsNone(result["summary"]["first_failing_delta_ms"])
        self.assertEqual(render_probe_json(result), render_probe_json(result))
        text = render_probe_text(result)
        self.assertIn("PreemptTrace probe: PASS", text)
        self.assertIn("First failing: none", text)

    def test_failing_text_shows_runs_and_exit_code(self):
        code, output, error = self.run_cli([
            "probe", str(SHIFTABLE), "--contract", str(CONTRACT),
            "--event-id", "stop-shift", "--min-delta-ms", "-300",
            "--max-delta-ms", "0", "--step-ms", "50",
        ])
        self.assertEqual((code, error), (1, ""))
        self.assertIn("PreemptTrace probe: FAIL", output)
        self.assertIn("3 passing, 4 failing", output)
        self.assertIn("delta -300..-200 ms: FAIL (new: ACTION_AFTER_STOP, STOP_ACK_LATE)", output)
        self.assertIn("delta -150 ms: FAIL (new: ACTION_AFTER_STOP)", output)
        self.assertIn("delta -100..0 ms: PASS", output)
        self.assertIn("Schedule-only sweep", output)

    def test_json_output_file_matches_stdout(self):
        output_path = self.directory / "probe.json"
        arguments = [
            "probe", str(SHIFTABLE), "--contract", str(CONTRACT),
            "--event-id", "stop-shift", "--min-delta-ms", "0",
            "--max-delta-ms", "50", "--step-ms", "50",
            "--format", "json", "--output", str(output_path),
        ]
        first = self.run_cli(arguments)
        second = self.run_cli(arguments)
        self.assertEqual(first[0], 0)
        self.assertEqual(first, second)
        self.assertEqual(first[1], output_path.read_text(encoding="utf-8"))
        self.assertTrue(json.loads(first[1])["passed"])

    def test_invalid_grid_and_target_are_input_errors(self):
        cases = [
            (("missing", -10, 10, 5), "No event"),
            (("action-shift", -10, 10, 5), "not a stop"),
            (("stop-shift", 10, 20, 0), "step_ms must be a positive"),
            (("stop-shift", 20, 10, 5), "must not exceed"),
            (("stop-shift", -301, 0, 50), "negative t_ms"),
            (("stop-shift", 0, MAX_PROBE_SAMPLES * 2, 1), "at most 1001"),
        ]
        for arguments, fragment in cases:
            with self.subTest(arguments=arguments), self.assertRaisesRegex(InputError, fragment):
                probe_stop(self.events, self.contract, *arguments)

    def test_shifted_schedule_must_remain_structurally_valid(self):
        events = [
            event("obs", "observation", 0, seq=1),
            event("stop", "interrupt", 100, kind="stop"),
            event("ack", "stop_ack", 120, stop_id="stop"),
            event("resume", "resume", 140, stop_id="stop"),
            event("out", "outcome", 150, success=True),
        ]
        with self.assertRaisesRegex(InputError, "invalid trace"):
            probe_stop(events, self.contract, "stop", 50, 50, 50)
        ok = probe_stop(events, self.contract, "stop", 0, 0, 1)
        self.assertTrue(ok["passed"])

    def test_probe_cli_invalid_grid_exits_two(self):
        code, _, error = self.run_cli([
            "probe", str(SHIFTABLE), "--contract", str(CONTRACT),
            "--event-id", "stop-shift", "--min-delta-ms", "-400",
            "--max-delta-ms", "0", "--step-ms", "50",
        ])
        self.assertEqual(code, 2)
        self.assertIn("negative t_ms", error)


if __name__ == "__main__":
    unittest.main()
