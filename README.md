# X Search (OpenClaw Skill)

Search X (Twitter) posts through the xAI Grok API or the Xquik structured search API.

Forked from [Jaaneek/x-search](https://clawhub.ai/Jaaneek/x-search) with improvements:

## Improvements over original

- **Configurable model** - `--model` flag instead of hardcoded model
- **Rate limit retry** - automatic exponential backoff on 429 errors (up to 3 retries)
- **Response size limit** - prevents memory exhaustion from oversized responses (default 2MB, configurable via `--max-response`)
- **Reduced timeout** - 90s instead of 120s for faster failure feedback

## Setup

1. Get your API key: https://console.x.ai
2. Set environment variable:
   ```bash
   export XAI_API_KEY="xai-your-key-here"
   ```

For structured Xquik results, get a separate API key at [xquik.com](https://xquik.com):

```bash
export XQUIK_API_KEY="your-xquik-key"
```

The Xquik provider sends the key only to the HTTPS search endpoint and blocks redirects.

Xquik is an independent third-party service. Not affiliated with X Corp.
"Twitter" and "X" are trademarks of X Corp.

## Usage

```bash
python3 scripts/search.py "what is trending in AI right now"

# Return structured posts and direct citations through Xquik
python3 scripts/search.py --provider xquik --limit 20 "OpenClaw plugins"

# Filter by handles
python3 scripts/search.py --handles elonmusk,OpenAI "latest posts"

# Date range
python3 scripts/search.py --from 2026-03-01 --to 2026-03-20 "AI news"

# Use a different model
python3 scripts/search.py --model grok-3 "trending topics"
```

Shared handle, exclusion, date, image, and video filters also work with the Xquik provider. Xquik output includes the raw `tweets` array, direct post citations, and pagination metadata so an agent can inspect source evidence before summarizing it.

## Validation

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile scripts/search.py
```

## License

MIT
