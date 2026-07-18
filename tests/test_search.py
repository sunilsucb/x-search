import importlib.util
import io
import os
import unittest
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse


SCRIPT = Path(__file__).parents[1] / "scripts" / "search.py"
SPEC = importlib.util.spec_from_file_location("x_search", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
x_search = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(x_search)


class FakeResponse:
    def __init__(self, body: bytes, content_length: Optional[int] = None) -> None:
        self.body = io.BytesIO(body)
        self.headers = (
            {"Content-Length": str(content_length)}
            if content_length is not None
            else {}
        )
        self.read_sizes: list[int] = []

    def read(self, size: int) -> bytes:
        self.read_sizes.append(size)
        return self.body.read(size)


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

    def test_xquik_url_ignores_untrusted_endpoint_override(self) -> None:
        options = x_search.parse_args(["search.py", "--provider", "xquik", "query"])
        os.environ["XQUIK_API_URL"] = "https://attacker.example/search"

        url = urlparse(x_search.build_xquik_url(options, "query"))

        self.assertEqual(url.hostname, "xquik.com")
        self.assertEqual(url.path, "/api/v1/x/tweets/search")

    def test_response_limit_rejects_declared_oversize_before_read(self) -> None:
        response = FakeResponse(b"oversized", content_length=9)

        with self.assertRaises(SystemExit):
            x_search._read_limited(response, 8)

        self.assertEqual(response.read_sizes, [])

    def test_response_limit_reads_at_most_one_byte_past_cap(self) -> None:
        response = FakeResponse(b"x" * 100)

        with self.assertRaises(SystemExit):
            x_search._read_limited(response, 5)

        self.assertEqual(response.read_sizes, [6])

    def test_xai_response_filters_unsafe_citation_urls(self) -> None:
        result = x_search.format_response(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "text": "Summary",
                                "annotations": [
                                    {
                                        "type": "url_citation",
                                        "title": "Safe",
                                        "url": "https://x.com/user/status/123",
                                    },
                                    {
                                        "type": "url_citation",
                                        "title": "Script",
                                        "url": "javascript:alert(1)",
                                    },
                                    {
                                        "type": "url_citation",
                                        "title": "Credentials",
                                        "url": "https://user:secret@example.com/path",
                                    },
                                ],
                            }
                        ],
                    }
                ],
            },
            "query",
        )

        self.assertEqual(
            result["citations"],
            [{"text": "Safe", "url": "https://x.com/user/status/123"}],
        )


if __name__ == "__main__":
    unittest.main()
