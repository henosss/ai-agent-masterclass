import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from discovery import extract_leads
from extraction import AnnouncementExtractor
from llm_provider import GeminiProvider


class DiagnosticTests(unittest.TestCase):
    def check(self, response, status, field="no_usable_response"):
        provider = GeminiProvider("test", api_key="private-marker", max_requests=1)
        extractor = AnnouncementExtractor(provider)
        with patch("llm_provider.urlopen") as send:
            if isinstance(response, Exception):
                send.side_effect = response
            else:
                send.return_value = io.BytesIO(json.dumps(response).encode())
            row, = extract_leads("በ1500 ሜትር፣ አሸናፊ፡ ምሳሌ ሯጭ፣ 4:18.62", extractor=extractor)
            send.assert_called_once()
        self.assertEqual(provider.usage.last_response, status)
        self.assertEqual(extractor.field_status, {"athlete_name": field})
        self.assertEqual(row.verification_status, "UNVERIFIED")
        if field != "accepted":
            self.assertIsNone(row.athlete_name)

    def test_transport(self):
        self.check(TimeoutError("private-marker"), "transport_error")
        self.check(HTTPError("url", 429, "private-marker", {}, None), "http_429")

    def test_response_format(self):
        self.check({}, "invalid_envelope")
        self.check({"choices": [{"finish_reason": "length"}]}, "truncated")
        for value, status in [("private-marker", "invalid_model_json"),
                              ("[]", "valid_json_wrong_type")]:
            self.check({"choices": [{"message": {"content": value}}]}, status)

    def test_evidence(self):
        for result, status in [({}, "missing"), ({"athlete_name": None}, "null"),
                               ({"athlete_name": "private-marker"}, "rejected_evidence_mismatch"),
                               ({"private-marker": 1}, "rejected_extra_fields"),
                               ({"athlete_name": "ምሳሌ ሯጭ"}, "accepted")]:
            self.check({"choices": [{"message": {"content": json.dumps(result)}}]},
                       "valid_json_object", status)
