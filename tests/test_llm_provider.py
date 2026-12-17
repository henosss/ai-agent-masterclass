import io
import json
import unittest
from unittest.mock import patch

from agent import Action
from llm_provider import GeminiProvider, LocalProvider, OpenAIProvider, SimulatedProvider


def response(decision):
    return io.StringIO(json.dumps({"choices": [{"message": {"content": json.dumps(decision)}}]}))


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.context = dict(objective="Screen", collected_information={"athlete": {"age": 20}},
                            last_tool_result=None)

    @patch("llm_provider.urlopen")
    def test_screening(self, request):
        for provider in (SimulatedProvider(), OpenAIProvider("test", "key"),
                         GeminiProvider("test", "key"), LocalProvider("test")):
            request.side_effect = [response({"kind": "tool"}), response({"kind": "complete"})]
            self.assertEqual(provider(self.context), Action("tool", "evaluate_athlete", {"age": 20}))
            self.assertEqual(provider(dict(self.context, last_tool_result={})), Action("complete"))

    @patch("llm_provider.urlopen")
    def test_local_rejects_unexpected_decisions(self, request):
        for decision in ({"kind": "complete"}, {"kind": "tool", "arguments": {}}, None):
            request.return_value = response(decision)
            self.assertEqual(LocalProvider("test")(self.context).kind, "defer")
            self.assertFalse(request.call_args.args[0].has_header("Authorization"))

    @patch("llm_provider.urlopen")
    def test_gemini(self, request):
        request.return_value = response({"kind": "defer", "reason": "Review"})
        with patch.dict("os.environ", GEMINI_API_KEY="test-key"):
            self.assertEqual(GeminiProvider("test")(self.context), Action("defer", reason="Review"))
        sent = request.call_args.args[0]
        self.assertEqual(sent.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(sent.host, "generativelanguage.googleapis.com")
