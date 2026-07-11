import importlib.util
import os
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse


SCRIPT = Path(__file__).parents[1] / "scripts" / "search.py"
SPEC = importlib.util.spec_from_file_location("x_search", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
x_search = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(x_search)


class XquikProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous_url = os.environ.get("XQUIK_API_URL")
        os.environ.pop("XQUIK_API_URL", None)

    def tearDown(self) -> None:
        if self.previous_url is None:
            os.environ.pop("XQUIK_API_URL", None)
        else:
            os.environ["XQUIK_API_URL"] = self.previous_url

    def test_parse_and_build_xquik_query(self) -> None:
        options = x_search.parse_args([
            "search.py",
            "--provider",
            "xquik",
            "--handles",
            "OpenClaw,xquik",
            "--from",
            "2026-07-01",
            "--images",
            "--limit",
            "25",
            "agent tools",
        ])
        x_search.validate(options)

        url = urlparse(x_search.build_xquik_url(options, "agent tools"))
        query = parse_qs(url.query)

        self.assertEqual(options["provider"], "xquik")
        self.assertEqual(query["limit"], ["25"])
        self.assertEqual(query["queryType"], ["Latest"])
        self.assertIn("(from:OpenClaw OR from:xquik)", query["q"][0])
        self.assertIn("since:2026-07-01", query["q"][0])
        self.assertIn("filter:images", query["q"][0])

    def test_format_xquik_response_preserves_evidence(self) -> None:
        result = x_search.format_xquik_response(
            {
                "tweets": [
                    {
                        "id": "123",
                        "text": "Structured result",
                        "created": 1783684800,
                        "author": {"username": "xquik"},
                    }
                ],
                "has_more": True,
                "next_cursor": "cursor",
            },
            "structured search",
        )

        self.assertEqual(result["provider"], "xquik")
        self.assertEqual(result["tweets"][0]["id"], "123")
        self.assertEqual(result["citations"][0]["url"], "https://x.com/xquik/status/123")
        self.assertTrue(result["has_more"])

    def test_error_message_uses_structured_fields_only(self) -> None:
        raw = b'{"message":"Request failed safely","debug":"secret-value"}'

        message = x_search._extract_error_message(raw)

        self.assertEqual(message, "Request failed safely")
        self.assertNotIn("secret-value", message)
        nested = x_search._extract_error_message(
            b'{"error":{"message":{"debug":"secret-value"}}}'
        )
        self.assertEqual(nested, "")

    def test_xquik_url_requires_https(self) -> None:
        options = x_search.parse_args(["search.py", "--provider", "xquik", "query"])
        os.environ["XQUIK_API_URL"] = "http://example.com/search"

        with self.assertRaises(SystemExit):
            x_search.build_xquik_url(options, "query")


if __name__ == "__main__":
    unittest.main()
