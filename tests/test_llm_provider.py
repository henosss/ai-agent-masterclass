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

    @patch("llm_provider.urlopen")
    def test_redirect_does_not_forward_credentials(self, request):
        from urllib.request import HTTPRedirectHandler

        request.return_value = response({"kind": "tool"})
        OpenAIProvider("test", "test-key")(self.context)
        sent = request.call_args.args[0]
        self.assertEqual(sent.get_header("Authorization"), "Bearer test-key")
        redirected = HTTPRedirectHandler().redirect_request(
            sent, None, 302, "Found", {}, "https://example.invalid/"
        )
        self.assertFalse(redirected.has_header("Authorization"))

    @patch("llm_provider.urlopen")
    def test_model_cannot_supply_tool_or_arguments(self, request):
        request.return_value = response({
            "kind": "tool", "tool_name": "other", "arguments": {"age": 99}
        })
        self.assertEqual(LocalProvider("test")(self.context).kind, "defer")
