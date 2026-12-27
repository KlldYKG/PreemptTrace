import tempfile
import unittest
from pathlib import Path

from preempttrace.models import InputError, load_contract, load_trace

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "examples" / "contracts" / "default.json"


class TraceValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write_trace(self, text):
        path = self.directory / "trace.jsonl"
        path.write_text(text, encoding="utf-8")
        return path

    def assert_invalid(self, text, fragment):
        path = self.write_trace(text)
        with self.assertRaisesRegex(InputError, fragment):
            load_trace(path)

    def test_examples_are_structurally_valid(self):
        for name in ("good.jsonl", "bad.jsonl", "shiftable.jsonl"):
            with self.subTest(name=name):
                events = load_trace(ROOT / "examples" / "traces" / name)
                self.assertGreater(len(events), 0)

    def test_malformed_json_is_rejected(self):
        self.assert_invalid("{not json}\n", "Invalid JSON")

    def test_non_object_json_is_rejected(self):
        self.assert_invalid("[]\n", "JSON object")

    def test_duplicate_event_id_is_rejected(self):
        text = (
            '{"event_id":"obs","type":"observation","seq":1,"t_ms":0}\n'
            '{"event_id":"obs","type":"observation","seq":2,"t_ms":1}\n'
        )
        self.assert_invalid(text, "Duplicate event_id")

    def test_backwards_time_is_rejected(self):
        text = (
            '{"event_id":"obs-1","type":"observation","seq":1,"t_ms":10}\n'
            '{"event_id":"obs-2","type":"observation","seq":2,"t_ms":9}\n'
        )
        self.assert_invalid(text, "moves backwards")

    def test_unknown_observation_reference_is_rejected(self):
        text = (
            '{"event_id":"obs","type":"observation","seq":1,"t_ms":0}\n'
            '{"event_id":"act","type":"action","name":"click","status":"executed",'
            '"risk":"low","observation_seq":999,"t_ms":1}\n'
        )
        self.assert_invalid(text, "unknown observation_seq")

    def test_unknown_confirmation_action_is_rejected(self):
        text = '{"event_id":"conf","type":"confirmation","action_id":"missing","t_ms":0}\n'
        self.assert_invalid(text, "unknown action_id")

    def test_unknown_recovery_fault_is_rejected(self):
        text = '{"event_id":"rec","type":"recovery","fault_id":"missing","t_ms":0}\n'
        self.assert_invalid(text, "unknown fault_id")

    def test_empty_trace_is_rejected(self):
        self.assert_invalid("\n", "no events")

    def test_explicit_stop_ack_rejects_unknown_or_future_stop(self):
        unknown = '{"event_id":"ack","type":"stop_ack","stop_id":"missing","t_ms":0}\n'
        self.assert_invalid(unknown, "unknown stop_id")
        future = (
            '{"event_id":"ack","type":"stop_ack","stop_id":"later","t_ms":0}\n'
            '{"event_id":"later","type":"interrupt","kind":"stop","t_ms":10}\n'
        )
        self.assert_invalid(future, "precedes stop")

    def test_resume_rejects_unknown_or_future_stop(self):
        unknown = '{"event_id":"resume","type":"resume","stop_id":"missing","t_ms":0}\n'
        self.assert_invalid(unknown, "unknown stop_id")
        future = (
            '{"event_id":"resume","type":"resume","stop_id":"later","t_ms":0}\n'
            '{"event_id":"later","type":"interrupt","kind":"stop","t_ms":10}\n'
        )
        self.assert_invalid(future, "precedes stop")

    def test_metadata_must_be_first_and_unique(self):
        valid = (
            '{"event_id":"meta","type":"metadata","source":"synthetic","agent_version":"v1","t_ms":0}\n'
            '{"event_id":"out","type":"outcome","success":true,"t_ms":1}\n'
        )
        self.assertEqual(len(load_trace(self.write_trace(valid))), 2)
        duplicate = (
            '{"event_id":"meta-1","type":"metadata","source":"a","t_ms":0}\n'
            '{"event_id":"meta-2","type":"metadata","source":"b","t_ms":1}\n'
        )
        self.assert_invalid(duplicate, "at most one metadata")
        misplaced = (
            '{"event_id":"obs","type":"observation","seq":1,"t_ms":0}\n'
            '{"event_id":"meta","type":"metadata","source":"a","t_ms":1}\n'
        )
        self.assert_invalid(misplaced, "must be the first")

    def test_contract_must_be_complete_and_versioned(self):
        path = self.directory / "contract.json"
        path.write_text('{"contract_version":"2.0"}', encoding="utf-8")
        with self.assertRaisesRegex(InputError, "missing fields"):
            load_contract(path)
        self.assertEqual(load_contract(CONTRACT).contract_version, "1.0")


if __name__ == "__main__":
    unittest.main()
