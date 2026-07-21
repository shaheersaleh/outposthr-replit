from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from app.auth.oauth import OAUTH_SSL_CONTEXT, _request_json


class OAuthHttpTests(unittest.TestCase):
    @patch("app.auth.oauth.urlopen")
    def test_provider_requests_use_the_certifi_ssl_context(self, urlopen) -> None:
        response = MagicMock()
        response.read.return_value = json.dumps({"ok": True}).encode()
        urlopen.return_value.__enter__.return_value = response

        result = _request_json("https://provider.example/token")

        self.assertEqual(result, {"ok": True})
        self.assertIs(urlopen.call_args.kwargs["context"], OAUTH_SSL_CONTEXT)
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 15)


if __name__ == "__main__":
    unittest.main()
