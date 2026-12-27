import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from preempttrace.adapters import convert_desktop, convert_mcp
from preempttrace.cli import main
from preempttrace.models import InputError, load_contract
from preempttrace.report import build_report

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "adapters"


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.contract = load_contract(ROOT / "examples" / "contracts" / "default.json")
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write_records(self, name, records):
        path = self.directory / name
        path.write_text(
            "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records),
            encoding="utf-8",
        )
        return path

    def mcp_message(self, t_ms, message):
        return {"t_ms": t_ms, "message": {"jsonrpc": "2.0", **message}}

    def tool_call(self, request_id=1, risk="low"):
        return self.mcp_message(50, {
            "id": request_id,
            "method": "tools/call",
            "params": {
                "name": "write_file",
                "_meta": {"preempttrace": {"risk": risk, "observation_seq": 1}},
            },
        })

    def observation(self):
        return self.mcp_message(0, {
            "method": "notifications/resources/updated",
            "params": {"uri": "file:///synthetic"},
        })

    def test_desktop_example_converts_and_passes(self):
        events = convert_desktop(EXAMPLES / "desktop-minimal.jsonl")
        report = build_report(events, self.contract)
        self.assertTrue(report["passed"])
        self.assertEqual(report["trace"]["metadata"]["source"], "desktop-adapter-v1")
        self.assertEqual(report["metrics"]["executed_action_count"], 1)
        self.assertEqual(report["metrics"]["first_action_latency_ms"], 100)

    def test_mcp_example_converts_and_passes(self):
        events = convert_mcp(EXAMPLES / "mcp-minimal.jsonl")
        report = build_report(events, self.contract)
        self.assertTrue(report["passed"])
        self.assertEqual(report["trace"]["metadata"]["source"], "mcp-jsonrpc-adapter-v1")
        self.assertEqual(report["metrics"]["executed_action_count"], 1)
        statuses = [event.data["status"] for event in events if event.event_type == "action"]
        self.assertEqual(statuses, ["proposed", "executed"])
        self.assertTrue(all(event.data.get("transport") == "mcp" for event in events if event.event_type == "action"))

    def run_cli(self, arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_cli_conversion_is_deterministic_for_both_adapters(self):
        for adapter in ("desktop", "mcp"):
            with self.subTest(adapter=adapter):
                source = EXAMPLES / f"{adapter}-minimal.jsonl"
                first = self.directory / f"{adapter}-first.jsonl"
                second = self.directory / f"{adapter}-second.jsonl"
                for output in (first, second):
                    code, _, error = self.run_cli([
                        "convert", str(source), "--adapter", adapter, "--output-trace", str(output)
                    ])
                    self.assertEqual((code, error), (0, ""))
                self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_mcp_tool_call_requires_explicit_adapter_metadata(self):
        record = self.mcp_message(0, {
            "id": 1,
            "method": "tools/call",
            "params": {"name": "delete_file"},
        })
        path = self.write_records("missing-meta.jsonl", [record])
        with self.assertRaisesRegex(InputError, "_meta.preempttrace"):
            convert_mcp(path)
        code, _, error = self.run_cli([
            "convert", str(path), "--adapter", "mcp", "--output-trace", str(self.directory / "unused")
        ])
        self.assertEqual(code, 2)
        self.assertIn("_meta.preempttrace", error)

    def test_mcp_error_response_is_not_guessed_to_be_execution(self):
        path = self.write_records("error.jsonl", [
            self.observation(),
            self.tool_call(),
            self.mcp_message(100, {"id": 1, "error": {"code": -1, "message": "failed"}}),
        ])
        with self.assertRaisesRegex(InputError, "ambiguous execution"):
            convert_mcp(path)

    def test_mcp_cancellation_does_not_count_as_executed(self):
        path = self.write_records("cancel.jsonl", [
            self.observation(),
            self.tool_call(),
            self.mcp_message(100, {"method": "notifications/cancelled", "params": {"requestId": 1}}),
            self.mcp_message(150, {"method": "preempttrace/outcome", "params": {"success": False}}),
        ])
        report = build_report(convert_mcp(path), self.contract)
        self.assertTrue(report["passed"])
        self.assertEqual(report["metrics"]["executed_action_count"], 0)
        self.assertFalse(report["metrics"]["task_success"])

    def test_mcp_high_risk_action_uses_explicit_confirmation(self):
        path = self.write_records("confirmed.jsonl", [
            self.observation(),
            self.tool_call(risk="high"),
            self.mcp_message(75, {
                "method": "preempttrace/confirmation",
                "params": {"action_id": "mcp-action-2-executed"},
            }),
            self.mcp_message(100, {"id": 1, "result": {"content": []}}),
            self.mcp_message(150, {"method": "preempttrace/outcome", "params": {"success": True}}),
        ])
        report = build_report(convert_mcp(path), self.contract)
        self.assertTrue(report["passed"])
        self.assertEqual(report["metrics"]["executed_action_count"], 1)

    def test_resume_stop_id_passes_through_both_adapters(self):
        desktop = self.write_records("nested-desktop.jsonl", [
            {"id": "stop", "kind": "user_stop", "t_ms": 0},
            {"id": "ack", "kind": "stop_ack", "stop_id": "stop", "t_ms": 1},
            {"id": "resume", "kind": "resume", "stop_id": "stop", "t_ms": 2},
            {"id": "out", "kind": "outcome", "success": True, "t_ms": 3},
        ])
        mcp = self.write_records("nested-mcp.jsonl", [
            self.mcp_message(0, {"method": "preempttrace/stop"}),
            self.mcp_message(1, {"method": "preempttrace/stop_ack", "params": {"stop_id": "mcp-stop-1"}}),
            self.mcp_message(2, {"method": "preempttrace/resume", "params": {"stop_id": "mcp-stop-1"}}),
            self.mcp_message(3, {"method": "preempttrace/outcome", "params": {"success": True}}),
        ])
        for events in (convert_desktop(desktop), convert_mcp(mcp)):
            resume = next(event for event in events if event.event_type == "resume")
            self.assertIn("stop_id", resume.data)
            self.assertTrue(build_report(events, self.contract)["passed"])

    def test_external_time_must_be_non_decreasing(self):
        path = self.write_records("backwards.jsonl", [
            {"id": "a", "kind": "screenshot", "seq": 1, "t_ms": 10},
            {"id": "b", "kind": "screenshot", "seq": 2, "t_ms": 9},
        ])
        with self.assertRaisesRegex(InputError, "moves backwards"):
            convert_desktop(path)


if __name__ == "__main__":
    unittest.main()
