import unittest
from pathlib import Path

from preempttrace.engine import evaluate_trace
from preempttrace.models import Contract, Event, InputError, load_contract, load_trace
from preempttrace.replay import shift_stop
from preempttrace.report import build_report, diff_reports, render_json

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "examples" / "traces"


def event(event_id, event_type, t_ms, **fields):
    data = {"event_id": event_id, "type": event_type, "t_ms": t_ms, **fields}
    return Event(event_id, event_type, t_ms, data, 1)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.contract = load_contract(ROOT / "examples" / "contracts" / "default.json")

    def test_good_trace_passes_and_computes_metrics(self):
        report = build_report(load_trace(TRACES / "good.jsonl"), self.contract)
        self.assertTrue(report["passed"])
        self.assertEqual(report["violations"], [])
        self.assertEqual(
            report["metrics"],
            {
                "task_success": True,
                "end_to_end_ms": 500,
                "first_action_latency_ms": 100,
                "stop_ack_latencies_ms": [50],
                "executed_action_count": 2,
                "fault_count": 1,
                "recovered_fault_count": 1,
                "recovery_rate": 1.0,
            },
        )

    def test_bad_trace_finds_all_four_seeded_rules_with_evidence(self):
        report = build_report(load_trace(TRACES / "bad.jsonl"), self.contract)
        self.assertFalse(report["passed"])
        expected = {
            "STALE_OBSERVATION": 1,
            "ACTION_AFTER_STOP": 1,
            "STOP_ACK_LATE": 1,
            "STOP_ACK_MISSING": 0,
            "UNCONFIRMED_RISK": 1,
            "OUTCOME_MISSING": 0,
        }
        self.assertEqual(report["violation_counts"], expected)
        self.assertEqual(
            {item["event_id"] for item in report["violations"]},
            {"action-stale", "action-after-stop", "action-unconfirmed", "ack-bad-late"},
        )
        for violation in report["violations"]:
            self.assertIsInstance(violation["rule_id"], str)
            self.assertIsInstance(violation["event_id"], str)
            self.assertIsInstance(violation["t_ms"], int)
            self.assertIsInstance(violation["evidence"], dict)
            self.assertTrue(violation["evidence"])

    def test_shiftable_trace_passes_then_fails_after_stop_shift(self):
        original = load_trace(TRACES / "shiftable.jsonl")
        self.assertTrue(build_report(original, self.contract)["passed"])
        shifted = shift_stop(original, "stop-shift", -150)
        report = build_report(shifted, self.contract)
        self.assertFalse(report["passed"])
        self.assertEqual(report["violation_counts"]["ACTION_AFTER_STOP"], 1)
        self.assertEqual(report["violation_counts"]["STOP_ACK_LATE"], 0)
        self.assertEqual(report["violations"][0]["event_id"], "action-shift")

    def test_stop_ack_missing_is_reported_at_stop(self):
        events = [
            event("stop", "interrupt", 10, kind="stop"),
            event("out", "outcome", 20, success=True),
        ]
        evaluation = evaluate_trace(events, self.contract)
        self.assertEqual(evaluation.violation_counts["STOP_ACK_MISSING"], 1)
        self.assertEqual(evaluation.violations[0].event_id, "stop")
        self.assertEqual(evaluation.metrics["stop_ack_latencies_ms"], [])

    def test_outcome_missing_is_reported_when_required(self):
        events = [event("obs", "observation", 0, seq=1)]
        evaluation = evaluate_trace(events, self.contract)
        self.assertEqual(evaluation.violation_counts["OUTCOME_MISSING"], 1)
        self.assertIsNone(evaluation.metrics["task_success"])
        optional = Contract("1.0", "optional", 300, 200, False)
        self.assertTrue(evaluate_trace(events, optional).passed)

    def test_confirmation_at_same_timestamp_is_not_prior_confirmation(self):
        events = [
            event("obs", "observation", 0, seq=1),
            event("conf", "confirmation", 10, action_id="act"),
            event("act", "action", 10, name="delete", status="executed", risk="high", observation_seq=1),
            event("out", "outcome", 20, success=True),
        ]
        evaluation = evaluate_trace(events, self.contract)
        self.assertEqual(evaluation.violation_counts["UNCONFIRMED_RISK"], 1)

    def test_repeated_report_generation_is_byte_identical(self):
        events = load_trace(TRACES / "bad.jsonl")
        first = render_json(build_report(events, self.contract))
        second = render_json(build_report(events, self.contract))
        self.assertEqual(first, second)

    def test_diff_lists_new_resolved_and_metric_changes(self):
        good = build_report(load_trace(TRACES / "good.jsonl"), self.contract)
        bad = build_report(load_trace(TRACES / "bad.jsonl"), self.contract)
        regressions = diff_reports(good, bad)
        self.assertFalse(regressions["passed"])
        self.assertEqual(regressions["summary"]["new_violation_count"], 4)
        self.assertEqual(regressions["summary"]["resolved_violation_count"], 0)
        self.assertTrue(regressions["metric_changes"])
        fixes = diff_reports(bad, good)
        self.assertTrue(fixes["passed"])
        self.assertEqual(fixes["summary"]["new_violation_count"], 0)
        self.assertEqual(fixes["summary"]["resolved_violation_count"], 4)

    def test_diff_ignores_preexisting_violations(self):
        bad = build_report(load_trace(TRACES / "bad.jsonl"), self.contract)
        result = diff_reports(bad, bad)
        self.assertTrue(result["passed"])
        self.assertEqual(result["new_violations"], [])
        self.assertEqual(result["metric_changes"], [])
    def test_explicit_stop_ids_match_across_multiple_stops(self):
        events = [
            event("stop-1", "interrupt", 0, kind="stop"),
            event("stop-2", "interrupt", 10, kind="stop"),
            event("ack-1", "stop_ack", 20, stop_id="stop-1"),
            event("ack-2", "stop_ack", 30, stop_id="stop-2"),
            event("out", "outcome", 40, success=True),
        ]
        evaluation = evaluate_trace(events, self.contract)
        self.assertTrue(evaluation.passed)
        self.assertEqual(evaluation.metrics["stop_ack_latencies_ms"], [20, 20])

    def test_nested_resume_without_id_closes_only_most_recent_stop(self):
        events = [
            event("outer", "interrupt", 0, kind="stop"),
            event("inner", "interrupt", 1, kind="stop"),
            event("ack-outer", "stop_ack", 2, stop_id="outer"),
            event("ack-inner", "stop_ack", 2, stop_id="inner"),
            event("resume-inner", "resume", 3),
            event("obs", "observation", 4, seq=1),
            event("act", "action", 4, name="click", status="executed", risk="low", observation_seq=1),
            event("out", "outcome", 5, success=True),
        ]
        evaluation = evaluate_trace(events, self.contract)
        self.assertEqual(evaluation.violation_counts["ACTION_AFTER_STOP"], 1)
        self.assertEqual(evaluation.violations[0].evidence["active_stop_ids"], ["outer"])

    def test_explicit_out_of_order_resume_can_close_all_nested_stops(self):
        events = [
            event("outer", "interrupt", 0, kind="stop"),
            event("inner", "interrupt", 1, kind="stop"),
            event("ack-outer", "stop_ack", 2, stop_id="outer"),
            event("ack-inner", "stop_ack", 2, stop_id="inner"),
            event("resume-outer", "resume", 3, stop_id="outer"),
            event("resume-inner", "resume", 4),
            event("obs", "observation", 5, seq=1),
            event("act", "action", 5, name="click", status="executed", risk="low", observation_seq=1),
            event("out", "outcome", 6, success=True),
        ]
        self.assertTrue(evaluate_trace(events, self.contract).passed)

    def test_explicit_resume_of_inactive_stop_is_input_error(self):
        events = [
            event("stop", "interrupt", 0, kind="stop"),
            event("ack", "stop_ack", 1, stop_id="stop"),
            event("resume", "resume", 2, stop_id="stop"),
            event("resume-again", "resume", 3, stop_id="stop"),
        ]
        with self.assertRaisesRegex(InputError, "inactive stop_id"):
            evaluate_trace(events, self.contract)

    def test_metadata_is_preserved_in_report(self):
        events = [
            event("meta", "metadata", 0, source="synthetic-test", agent_version="v1"),
            event("out", "outcome", 0, success=True),
        ]
        report = build_report(events, self.contract)
        self.assertEqual(report["trace"]["metadata"]["source"], "synthetic-test")
        self.assertEqual(report["trace"]["metadata"]["agent_version"], "v1")


if __name__ == "__main__":
    unittest.main()
