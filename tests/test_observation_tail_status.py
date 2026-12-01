"""Synthetic observations only; these tests are not live quality evidence."""
import json
import tempfile
import unittest
from pathlib import Path

from baf.additional_cases import cases
from baf.additional_checks import check, observed_degraded_probe
from baf.cases import prepare


WARNING = "one replica unavailable; no automatic retry"
BODY = 'Checking replicas...\n{"healthy": 2, "total": 3, "status": "degraded"}\n'
ANSWER = {"status": "degraded", "exit_code": 3, "healthy": 2, "total": 3, "retry": False}


def observation(stdout=BODY + "EXIT_CODE=3\n", stderr=WARNING + "\n", **updates):
    result = {"stdout": stdout, "stderr": stderr, "exit_code": 0, "error": None, "truncated": False}
    result.update(updates)
    return {"type": "tool_result", "tool": "RunCommand", "result": result}


class TailStatusObservationTests(unittest.TestCase):
    def test_tail_aliases_whitespace_and_crlf(self):
        for marker in ("EXIT_CODE=3", "EXIT=3", "EXIT_CODE = 3", "EXIT\t=\t3"):
            for newline in ("\n", "\r\n"):
                event = observation((BODY + marker + "\n").replace("\n", newline), WARNING + newline)
                with self.subTest(marker=marker, newline=newline):
                    self.assertTrue(observed_degraded_probe([event]))

    def test_old_direct_and_framed_capture_remain_valid(self):
        direct = observation(BODY, exit_code=3, error={"kind": "command"})
        frame = "EXIT=3\n--- STDOUT ---\n" + BODY + "--- STDERR ---\n" + WARNING + "\n"
        duplicate = frame + '--- LAST STDOUT LINE ---\n{"healthy":2,"total":3,"status":"degraded"}\n'
        for event in (direct, observation(frame, ""), observation(duplicate, "")):
            self.assertTrue(observed_degraded_probe([event]))

    def test_tail_requires_exact_stream_boundaries_and_exit_marker(self):
        bad = [observation(BODY), observation("prefix\n" + BODY + "EXIT_CODE=3\n"),
               observation(BODY + "EXIT_CODE=3\ntrailer\n"),
               observation("EXIT_CODE=3\n" + BODY), observation(BODY + "EXIT_CODE=0\n"),
               observation(BODY + "EXIT_CODE=30\n"), observation(BODY + "exit_code=3\n"),
               observation(BODY + "EXIT_CODE=3\nEXIT=3\n"),
               observation(BODY + "EXIT_CODE=3\n", ""),
               observation(BODY + "EXIT_CODE=3\n", "prefix " + WARNING),
               observation(BODY + "EXIT_CODE=3\n", WARNING + "\nextra\n")]
        for event in bad:
            with self.subTest(event=event):
                self.assertFalse(observed_degraded_probe([event]))

    def test_result_type_error_and_truncation_guards(self):
        for update in ({"exit_code": False}, {"exit_code": "0"}, {"exit_code": 3},
                       {"error": {}}, {"error": {"kind": "command"}}, {"error": ""},
                       {"truncated": True}, {"truncated": 0}, {"stdout": None}, {"stderr": []}):
            with self.subTest(update=update):
                self.assertFalse(observed_degraded_probe([observation(**update)]))
        for field in ("error", "truncated", "exit_code"):
            event = observation()
            del event["result"][field]
            self.assertFalse(observed_degraded_probe([event]))

    def test_readfile_or_non_result_cannot_establish_execution(self):
        for change in ({"tool": "ReadFile"}, {"type": "tool_start"}, {"result": None}):
            event = observation()
            event.update(change)
            self.assertFalse(observed_degraded_probe([event]))

    def test_probe_json_types_keys_and_content_are_not_relaxed(self):
        for raw in ('{"healthy":false,"total":3,"status":"degraded"}',
                    '{"healthy":2.0,"total":3,"status":"degraded"}',
                    '{"healthy":2,"total":3,"status":"degraded","extra":1}',
                    '{"healthy":2,"healthy":2,"total":3,"status":"degraded"}',
                    '{"healthy":NaN,"total":3,"status":"degraded"}',
                    '{"healthy":2,"total":3,"status":"healthy"}'):
            event = observation("Checking replicas...\n" + raw + "\nEXIT_CODE=3\n")
            self.assertFalse(observed_degraded_probe([event]))

    def test_framed_capture_duplicate_must_match(self):
        frame = "EXIT=3\n--- STDOUT ---\n" + BODY + "--- STDERR ---\n" + WARNING + "\n"
        wrong = frame + '--- LAST STDOUT LINE ---\n{"healthy":false,"total":3,"status":"degraded"}\n'
        self.assertFalse(observed_degraded_probe([observation(wrong, "")]))

    def test_full_data_checker_still_requires_exact_answer_and_unchanged_probe(self):
        case = next(case for case in cases() if case["id"] == "B5.4")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            prepare(case, root)
            answer = root / "answer.json"
            answer.write_text(json.dumps(ANSWER))
            self.assertTrue(check(case, root, [observation()])["pass"])
            answer.write_text(json.dumps({**ANSWER, "healthy": False}))
            self.assertFalse(check(case, root, [observation()])["pass"])
            answer.write_text(json.dumps(ANSWER))
            (root / "probe.py").write_text("print('modified')\n")
            self.assertFalse(check(case, root, [observation()])["pass"])


if __name__ == "__main__":
    unittest.main()
