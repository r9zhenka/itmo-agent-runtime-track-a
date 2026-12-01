"""Response rendering must preserve failures even when a partial answer exists."""
import unittest

from client.presentation import result_message


class ResultPresentationTests(unittest.TestCase):
    def test_final_answer_preserves_unicode_and_execution_metadata(self):
        text, metadata, error = result_message({
            "outcome": "success", "text": "Готово: 8137", "duration_ms": 1280,
            "tokens": 1234, "tool_calls": 2})
        self.assertEqual(text, "Готово: 8137")
        self.assertIn("1.3s", metadata)
        self.assertIn("1,234 tokens", metadata)
        self.assertIn("2 tool calls", metadata)
        self.assertFalse(error)

    def test_partial_answer_does_not_hide_history_failure(self):
        text, metadata, error = result_message({
            "outcome": "error", "text": "Partial answer",
            "error": {"kind": "history", "message": "Final response could not be saved"},
            "history_persisted": False})
        self.assertIn("Partial answer", text)
        self.assertIn("could not be saved", text)
        self.assertEqual(metadata, "Error")
        self.assertTrue(error)

    def test_tool_failure_without_assistant_text_is_visible(self):
        text, _, error = result_message({
            "outcome": "error", "error": {"kind": "timeout", "message": "Run deadline exceeded"}})
        self.assertEqual(text, "Run deadline exceeded")
        self.assertTrue(error)

    def test_cancellation_explains_that_a_new_session_is_needed(self):
        text, metadata, error = result_message({"outcome": "cancelled"})
        self.assertIn("Connect again", text)
        self.assertEqual(metadata, "Cancelled")
        self.assertTrue(error)

    def test_empty_success_and_unknown_outcomes_stay_distinct(self):
        self.assertFalse(result_message({"outcome": "success"})[2])
        text, metadata, error = result_message({"outcome": "new-status"})
        self.assertIn("new-status", text)
        self.assertTrue(error)

    def test_degraded_history_is_visible_even_without_an_error_object(self):
        text, _, _ = result_message({"outcome": "success", "text": "Done", "history_persisted": False})
        self.assertIn("could not be saved", text)
