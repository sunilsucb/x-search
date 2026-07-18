#!/usr/bin/env python3
"""Search X (Twitter) posts using the xAI Grok API."""

import json
import os
import re
import sys
import time
from datetime import datetime
import signal
from urllib.parse import urlencode, urlparse
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.error import URLError, HTTPError


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(newurl, code, f"Redirect to {newurl} blocked (auth safety)", headers, fp)


API_URL = "https://api.x.ai/v1/responses"
XQUIK_API_URL = "https://xquik.com/api/v1/x/tweets/search"
DEFAULT_MODEL = "grok-4.20-reasoning"
TIMEOUT_S = 90
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2MB default
MAX_RETRIES = 3
MAX_HANDLES = 10
MAX_XQUIK_LIMIT = 200
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HANDLE_RE = re.compile(r"^[a-zA-Z0-9_]{1,15}$")
FLAGS_WITH_VALUES = {
    "--exclude",
    "--from",
    "--handles",
    "--limit",
    "--max-response",
    "--model",
    "--provider",
    "--to",
}


def die(msg: str) -> None:
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(1)


def parse_args(argv: list[str]) -> dict:
    args = argv[1:]
    options: dict = {
        "handles": None,
        "exclude": None,
        "from_date": None,
        "to_date": None,
        "images": False,
        "limit": 20,
        "video": False,
        "model": DEFAULT_MODEL,
        "provider": "xai",
        "max_response": MAX_RESPONSE_BYTES,
        "query": [],
    }

    if not args or args[0] in ("-h", "--help"):
        print(
            'Usage: python3 search.py [--provider xai|xquik] [--handles h1,h2] [--exclude h1,h2] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--images] [--video] [--model MODEL] [--limit N] [--max-response BYTES] "<query>"',
            file=sys.stderr,
        )
        sys.exit(0 if args else 1)

    # Expand --flag=value into --flag value
    expanded: list[str] = []
    for a in args:
        if "=" in a and a.split("=", 1)[0] in FLAGS_WITH_VALUES:
            expanded.extend(a.split("=", 1))
        else:
            expanded.append(a)

    i = 0
    flags_done = False
    while i < len(expanded):
        arg = expanded[i]

        if arg == "--" and not flags_done:
            flags_done = True
            i += 1
            continue

        if not flags_done and arg in FLAGS_WITH_VALUES and (i + 1 >= len(expanded) or expanded[i + 1].startswith("--")):
            die(f"{arg} requires a value.")

        if not flags_done and arg == "--handles":
            i += 1
            options["handles"] = [h.strip().lstrip("@") for h in expanded[i].split(",") if h.strip().lstrip("@")]
        elif not flags_done and arg == "--exclude":
            i += 1
            options["exclude"] = [h.strip().lstrip("@") for h in expanded[i].split(",") if h.strip().lstrip("@")]
        elif not flags_done and arg == "--from":
            i += 1
            options["from_date"] = expanded[i]
        elif not flags_done and arg == "--to":
            i += 1
            options["to_date"] = expanded[i]
        elif not flags_done and arg == "--model":
            i += 1
            options["model"] = expanded[i]
        elif not flags_done and arg == "--provider":
            i += 1
            options["provider"] = expanded[i].lower()
        elif not flags_done and arg == "--limit":
            i += 1
            try:
                options["limit"] = int(expanded[i])
            except ValueError:
                die(f'--limit must be an integer, got "{expanded[i]}".')
        elif not flags_done and arg == "--max-response":
            i += 1
            try:
                options["max_response"] = int(expanded[i])
            except ValueError:
                die(f"--max-response must be an integer, got \"{expanded[i]}\".")
        elif not flags_done and arg == "--images":
            options["images"] = True
        elif not flags_done and arg == "--video":
            options["video"] = True
        elif not flags_done and arg.startswith("--"):
            die(f'Unknown flag "{arg}". Use --help for usage.')
        else:
            options["query"].append(arg)

        i += 1

    return options


def validate(options: dict) -> None:
    handles = options["handles"]
    exclude = options["exclude"]
    from_date = options["from_date"]
    to_date = options["to_date"]

    if handles is not None and exclude is not None:
        die("--handles and --exclude cannot be used together.")

    if handles is not None and len(handles) == 0:
        die("--handles value is empty.")

    if exclude is not None and len(exclude) == 0:
        die("--exclude value is empty.")

    for h in (handles or []) + (exclude or []):
        if not HANDLE_RE.match(h):
            die(f'"{h}" is not a valid X handle (letters, numbers, underscores, max 15 chars).')

    if handles and len(handles) > MAX_HANDLES:
        die(f"--handles accepts at most {MAX_HANDLES} handles, got {len(handles)}.")

    if exclude and len(exclude) > MAX_HANDLES:
        die(f"--exclude accepts at most {MAX_HANDLES} handles, got {len(exclude)}.")

    if from_date and not DATE_RE.match(from_date):
        die(f'--from must be YYYY-MM-DD format, got "{from_date}".')

    if to_date and not DATE_RE.match(to_date):
        die(f'--to must be YYYY-MM-DD format, got "{to_date}".')

    if from_date:
        try:
            datetime.strptime(from_date, "%Y-%m-%d")
        except ValueError:
            die(f'--from date "{from_date}" is not a valid date.')

    if to_date:
        try:
            datetime.strptime(to_date, "%Y-%m-%d")
        except ValueError:
            die(f'--to date "{to_date}" is not a valid date.')

    if from_date and to_date and from_date > to_date:
        die(f"--from date ({from_date}) must be before --to date ({to_date}).")

    if options["max_response"] <= 0:
        die("--max-response must be a positive integer.")

    if options["provider"] not in ("xai", "xquik"):
        die('--provider must be "xai" or "xquik".')

    if options["limit"] < 1 or options["limit"] > MAX_XQUIK_LIMIT:
        die(f"--limit must be between 1 and {MAX_XQUIK_LIMIT}.")


def build_tool_config(options: dict) -> dict:
    tool: dict = {"type": "x_search"}

    if options["handles"]:
        tool["allowed_x_handles"] = options["handles"]
    if options["exclude"]:
        tool["excluded_x_handles"] = options["exclude"]
    if options["from_date"]:
        tool["from_date"] = options["from_date"]
    if options["to_date"]:
        tool["to_date"] = options["to_date"]
    if options["images"]:
        tool["enable_image_understanding"] = True
    if options["video"]:
        tool["enable_video_understanding"] = True

    return tool


def _safe_get(obj: object, key: str, default: object = None) -> object:
    """Safely get a key from a dict-like object, returning default if obj is not a dict."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return default


def _safe_https_url(value: object) -> str:
    """Return a public HTTPS URL without embedded credentials."""
    if not isinstance(value, str):
        return ""
    parsed = urlparse(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return ""
    return value


def format_response(data: dict, query: str) -> dict:
    outputs = _safe_get(data, "output", [])
    if not isinstance(outputs, list):
        outputs = []
    usage = _safe_get(data, "usage", {})
    if not isinstance(usage, dict):
        usage = {}
    tool_details = _safe_get(usage, "server_side_tool_usage_details", {})
    if not isinstance(tool_details, dict):
        tool_details = {}

    message = next((o for o in outputs if isinstance(o, dict) and o.get("type") == "message"), None)
    content_blocks = _safe_get(message, "content", [])
    if not isinstance(content_blocks, list):
        content_blocks = []

    text = "\n\n".join(
        c.get("text", "")
        for c in content_blocks
        if isinstance(c, dict) and c.get("text")
    )
    annotations = [
        a
        for c in content_blocks if isinstance(c, dict)
        for a in (c.get("annotations") or []) if isinstance(a, dict)
    ]

    citations = []
    for annotation in annotations:
        if annotation.get("type") != "url_citation":
            continue
        citation_url = _safe_https_url(annotation.get("url"))
        if citation_url:
            citations.append(
                {"text": annotation.get("title", ""), "url": citation_url}
            )

    status = _safe_get(data, "status", "unknown") or "unknown"
    if status not in ("completed", "unknown"):
        error = _safe_get(data, "error", {})
        error_msg = error.get("message", "") if isinstance(error, dict) else str(error)
        text = f"Search {status}" + (f": {error_msg}" if error_msg else "") + ("\n\n" + text if text else "")

    return {
        "status": status,
        "query": query,
        "text": text,
        "citations": citations,
        "searches": tool_details.get("x_search_calls", 0),
        "tokens": {
            "input": usage.get("input_tokens", 0),
            "output": usage.get("output_tokens", 0),
        },
    }


def _read_limited(resp, max_bytes: int) -> bytes:
    """Read response with a size limit to prevent memory exhaustion."""
    headers = getattr(resp, "headers", {})
    content_length = headers.get("Content-Length", "") if headers else ""
    if str(content_length).isdigit() and int(content_length) > max_bytes:
        die(f"Response exceeded max size ({max_bytes} bytes).")

    chunks = []
    total = 0
    while True:
        chunk = resp.read(min(8192, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            die(f"Response exceeded max size ({max_bytes} bytes).")
        chunks.append(chunk)
    return b"".join(chunks)


def _extract_error_message(raw: bytes) -> str:
    """Extract a short structured API error without echoing arbitrary bodies."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return ""

    message = ""
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            nested_message = error.get("message")
            nested_code = error.get("code")
            if isinstance(nested_message, str):
                message = nested_message
            elif isinstance(nested_code, (str, int)):
                message = str(nested_code)
        elif isinstance(error, str):
            message = error
        if not message:
            top_message = data.get("message")
            if isinstance(top_message, str):
                message = top_message
    return " ".join(message.split())[:300]


def build_xquik_query(options: dict, query: str) -> str:
    """Translate shared filters into X search operators supported by Xquik."""
    parts = [query]
    handles = options.get("handles") or []
    if len(handles) == 1:
        parts.append(f"from:{handles[0]}")
    elif handles:
        parts.append("(" + " OR ".join(f"from:{handle}" for handle in handles) + ")")
    parts.extend(f"-from:{handle}" for handle in (options.get("exclude") or []))
    if options.get("from_date"):
        parts.append(f"since:{options['from_date']}")
    if options.get("to_date"):
        parts.append(f"until:{options['to_date']}")
    if options.get("images"):
        parts.append("filter:images")
    if options.get("video"):
        parts.append("filter:videos")
    return " ".join(parts)


def build_xquik_url(options: dict, query: str) -> str:
    params = urlencode({
        "q": build_xquik_query(options, query),
        "limit": options["limit"],
        "queryType": "Latest",
    })
    return f"{XQUIK_API_URL}?{params}"


def format_xquik_response(data: dict, query: str) -> dict:
    tweets = data.get("tweets")
    if not isinstance(tweets, list):
        die("Xquik response is missing the tweets array.")

    citations = []
    lines = []
    normalized_tweets = []
    for tweet in tweets:
        if not isinstance(tweet, dict):
            continue
        author = tweet.get("author") if isinstance(tweet.get("author"), dict) else {}
        raw_username = str(author.get("username") or "")
        username = raw_username if HANDLE_RE.fullmatch(raw_username) else "unknown"
        tweet_id = str(tweet.get("id") or "")
        url = (
            f"https://x.com/{username}/status/{tweet_id}"
            if tweet_id.isdigit()
            else ""
        )
        text_value = str(tweet.get("text") or "").strip()
        created_value = (
            tweet.get("created")
            or tweet.get("createdAt")
            or tweet.get("created_at")
        )
        created_at = str(created_value or "")
        normalized_tweets.append(tweet)
        header = f"@{username}" + (f" | {created_at}" if created_at else "")
        lines.append("\n".join(part for part in (header, text_value, url) if part))
        if url:
            citations.append({"text": f"@{username}", "url": url})

    return {
        "status": "completed",
        "provider": "xquik",
        "query": query,
        "text": "\n\n".join(lines),
        "tweets": normalized_tweets,
        "citations": citations,
        "has_more": bool(data.get("has_more", data.get("has_next_page"))),
        "next_cursor": str(data.get("next_cursor") or ""),
    }


def search_xquik(options: dict, query: str) -> None:
    api_key = os.environ.get("XQUIK_API_KEY", "").strip()
    if not api_key:
        die("XQUIK_API_KEY environment variable is not set.")

    req = Request(
        build_xquik_url(options, query),
        headers={
            "Accept": "application/json",
            "User-Agent": "OpenClaw/x-search",
            "x-api-key": api_key,
            "xquik-api-contract": "2026-04-29",
        },
        method="GET",
    )
    opener = build_opener(_NoRedirect)

    for attempt in range(MAX_RETRIES + 1):
        try:
            with opener.open(req, timeout=TIMEOUT_S) as resp:
                raw = _read_limited(resp, options["max_response"])
                data = json.loads(raw)
            break
        except HTTPError as e:
            if e.code == 429 and attempt < MAX_RETRIES:
                retry_after = e.headers.get("Retry-After", "")
                wait = int(retry_after) if retry_after.isdigit() else (2 ** attempt)
                print(f"Rate limited, retrying in {wait}s (attempt {attempt + 1}/{MAX_RETRIES})...", file=sys.stderr)
                time.sleep(wait)
                continue
            raw = e.read(options["max_response"]) if e.fp else b""
            message = _extract_error_message(raw)
            die(f"Xquik API error ({e.code})" + (f": {message}" if message else "."))
        except URLError as e:
            die(f"Network request failed: {e.reason}")
        except TimeoutError:
            die(f"Request timed out after {TIMEOUT_S}s.")
        except json.JSONDecodeError:
            die("Failed to parse Xquik response as JSON.")
        except OSError as e:
            die(f"Connection error: {e}")

    print(json.dumps(format_xquik_response(data, query), indent=2, ensure_ascii=False))


def search(options: dict) -> None:
    query = " ".join(w for w in options["query"] if w).strip()
    if not query:
        print("Error: No search query provided.", file=sys.stderr)
        print(
            'Usage: python3 search.py [--handles h1,h2] [--exclude h1,h2] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--images] [--video] "<query>"',
            file=sys.stderr,
        )
        sys.exit(1)

    if options["provider"] == "xquik":
        search_xquik(options, query)
        return

    api_key = os.environ.get("XAI_API_KEY", "").strip()
    if not api_key:
        die("XAI_API_KEY environment variable is not set.")

    body = json.dumps({
        "model": options["model"],
        "input": [{"role": "user", "content": query}],
        "tools": [build_tool_config(options)],
    }).encode()

    req = Request(
        API_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "OpenClaw/x-search",
        },
        method="POST",
    )

    opener = build_opener(_NoRedirect)
    max_response = options.get("max_response", MAX_RESPONSE_BYTES)

    for attempt in range(MAX_RETRIES + 1):
        try:
            with opener.open(req, timeout=TIMEOUT_S) as resp:
                raw = _read_limited(resp, max_response)
                data = json.loads(raw)
            break
        except HTTPError as e:
            # Retry on 429 with exponential backoff
            if e.code == 429 and attempt < MAX_RETRIES:
                retry_after = None
                try:
                    retry_after = int(e.headers.get("Retry-After", ""))
                except (ValueError, TypeError):
                    pass
                wait = retry_after if retry_after and retry_after > 0 else (2 ** attempt)
                print(f"Rate limited, retrying in {wait}s (attempt {attempt + 1}/{MAX_RETRIES})...", file=sys.stderr)
                time.sleep(wait)
                continue
            error_body = e.read(max_response) if e.fp else b""
            message = _extract_error_message(error_body)
            die(f"API error ({e.code})" + (f": {message}" if message else "."))
        except URLError as e:
            die(f"Network request failed: {e.reason}")
        except TimeoutError:
            die(f"Request timed out after {TIMEOUT_S}s.")
        except json.JSONDecodeError:
            die("Failed to parse API response as JSON.")
        except OSError as e:
            die(f"Connection error: {e}")

    output = format_response(data, query)
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    signal.signal(signal.SIGINT, lambda *_: (print("\nInterrupted.", file=sys.stderr), sys.exit(130)))
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    options = parse_args(sys.argv)
    validate(options)
    search(options)
