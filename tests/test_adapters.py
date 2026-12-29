import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from preempttrace.adapters import (
    ConversionRejected,
    convert_desktop,
    convert_mcp,
    convert_mcp_detailed,
    convert_mcp_session,
)
from preempttrace.cli import main
from preempttrace.models import InputError, load_contract, load_trace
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

    def test_full_session_converts_without_upstream_filtering(self):
        conversion = convert_mcp_session(EXAMPLES / "mcp-full-session.jsonl", "read-only-hint")
        self.assertEqual(len(conversion.events), 5)
        report = conversion.report()
        self.assertEqual(report["mode"], "full-session")
        self.assertEqual(report["risk_policy"], "read-only-hint")
        self.assertEqual(report["summary"], {"records": 12, "kept": 5, "skipped": 7, "rejected": 0})
        self.assertTrue(report["output"]["converted"])
        actions = [event for event in conversion.events if event.event_type == "action"]
        self.assertEqual([event.data["status"] for event in actions], ["proposed", "executed"])
        self.assertTrue(all(event.data["risk"] == "low" for event in actions))
        self.assertTrue(all(event.data["observation_seq"] == 1 for event in actions))
        action_decision = next(item for item in report["decisions"] if item["reason"] == "action.tool_proposed")
        self.assertEqual(action_decision["details"]["risk_source"], "tools/list.annotations.readOnlyHint")
        self.assertEqual(action_decision["details"]["observation_source"], "latest_prior_observation")
        self.assertTrue(build_report(conversion.events, self.contract)["passed"])

    def test_strict_mode_still_rejects_full_session(self):
        with self.assertRaisesRegex(ConversionRejected, "Unsupported MCP request method 'initialize'"):
            convert_mcp(EXAMPLES / "mcp-full-session.jsonl")

    def test_cli_full_session_report_is_deterministic(self):
        outputs = []
        for index in range(2):
            trace = self.directory / f"full-{index}.jsonl"
            report = self.directory / f"full-{index}.report.json"
            code, stdout, error = self.run_cli([
                "convert", str(EXAMPLES / "mcp-full-session.jsonl"), "--adapter", "mcp",
                "--mcp-full-session", "--risk-policy", "read-only-hint",
                "--output-trace", str(trace), "--conversion-report", str(report),
            ])
            self.assertEqual((code, error), (0, ""))
            self.assertIn("kept=5, skipped=7, rejected=0", stdout)
            outputs.append((trace.read_bytes(), report.read_bytes()))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(len(load_trace(self.directory / "full-0.jsonl")), 5)

    def test_read_only_hint_policy_is_conservative_and_audited(self):
        records = [
            self.mcp_message(0, {"id": 1, "method": "tools/list", "params": {}}),
            self.mcp_message(1, {"id": 1, "result": {"tools": [
                {"name": "read_only_tool", "annotations": {"readOnlyHint": True}},
                {"name": "write_tool", "annotations": {"readOnlyHint": False}},
            ]}}),
            self.observation(),
            self.mcp_message(2, {"id": 2, "method": "tools/call", "params": {"name": "read_only_tool"}}),
            self.mcp_message(3, {"id": 2, "result": {"content": []}}),
            self.mcp_message(4, {"id": 3, "method": "tools/call", "params": {"name": "write_tool"}}),
            self.mcp_message(5, {"id": 3, "result": {"content": []}}),
            self.mcp_message(6, {"id": 4, "method": "tools/call", "params": {"name": "unlisted_tool"}}),
            self.mcp_message(7, {"id": 4, "result": {"content": []}}),
            self.mcp_message(8, {"method": "preempttrace/outcome", "params": {"success": True}}),
        ]
        path = self.write_records("policy.jsonl", records)
        conversion = convert_mcp_session(path, "read-only-hint")
        risks = {
            event.data["name"]: event.data["risk"]
            for event in conversion.events
            if event.event_type == "action" and event.data["status"] == "executed"
        }
        self.assertEqual(risks, {"read_only_tool": "low", "write_tool": "high", "unlisted_tool": "high"})
        proposed = [item for item in conversion.report()["decisions"] if item["reason"] == "action.tool_proposed"]
        self.assertEqual(proposed[0]["details"]["risk_source"], "tools/list.annotations.readOnlyHint")
        self.assertEqual(proposed[2]["details"]["risk_source"], "policy:annotation_missing.conservative_high")

    def test_read_only_hint_requires_prior_observation(self):
        path = self.write_records("no-observation.jsonl", [
            self.mcp_message(0, {"id": 1, "method": "tools/list", "params": {}}),
            self.mcp_message(1, {"id": 1, "result": {"tools": [{"name": "read_file"}]}}),
            self.mcp_message(2, {"id": 2, "method": "tools/call", "params": {"name": "read_file"}}),
            self.mcp_message(3, {"id": 2, "result": {"content": []}}),
        ])
        with self.assertRaisesRegex(ConversionRejected, "no prior observation") as caught:
            convert_mcp_session(path, "read-only-hint")
        report = caught.exception.report()
        self.assertFalse(report["output"]["converted"])
        self.assertEqual(report["decisions"][-1]["action"], "rejected")
        self.assertEqual(report["summary"]["rejected"], 1)

    def test_unknown_session_message_rejects_and_writes_audit_report(self):
        path = self.write_records("unknown-session.jsonl", [
            self.mcp_message(0, {"id": 9, "method": "sampling/createMessage", "params": {}}),
        ])
        report_path = self.directory / "unknown.report.json"
        code, _, error = self.run_cli([
            "convert", str(path), "--adapter", "mcp", "--mcp-full-session",
            "--output-trace", str(self.directory / "unused.jsonl"),
            "--conversion-report", str(report_path),
        ])
        self.assertEqual(code, 2)
        self.assertIn("Unsupported MCP request method", error)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertFalse(report["output"]["converted"])
        self.assertEqual(report["summary"]["rejected"], 1)
        self.assertEqual(report["decisions"][-1]["reason"], "unsupported_request")
        self.assertFalse((self.directory / "unused.jsonl").exists())

    def test_policy_requires_full_session_mode(self):
        with self.assertRaisesRegex(InputError, "requires full-session mode"):
            convert_mcp_detailed(EXAMPLES / "mcp-minimal.jsonl", risk_policy="read-only-hint")

    def test_external_time_must_be_non_decreasing(self):
        path = self.write_records("backwards.jsonl", [
            {"id": "a", "kind": "screenshot", "seq": 1, "t_ms": 10},
            {"id": "b", "kind": "screenshot", "seq": 2, "t_ms": 9},
        ])
        with self.assertRaisesRegex(InputError, "moves backwards"):
            convert_desktop(path)


if __name__ == "__main__":
    unittest.main()
