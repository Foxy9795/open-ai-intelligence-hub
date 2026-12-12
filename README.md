# Open AI Intelligence Hub

A dated, source-linked catalog and cost calculator for AI infrastructure decisions. The 0.1.0 preview converts reviewed provider documentation into a versioned dataset and exposes the same records through CSV, JSON, a Python API, and a local HTTP API. This independent project is not affiliated with the vendors or upstream maintainers.

**First snapshot (2026-12-08):** 7 models, 11 request-pricing bands, 3 API references, 2 benchmark suites, 2 open-source tools, and 13 primary sources. Benchmark entries are suite metadata, not independently reproduced leaderboard scores. This is a small reviewed reference, not an exhaustive directory or current-price feed.

**Reviewed snapshot (2026-12-09):** Adds [Gemini 4 Carbon’s paid standard API rates](https://aistudio.google.com/docs/pricing#gemini-4-carbon) for synchronous requests. See the [dated report and changes](reports/2026-12-09-daily.md). Unchanged sources retain their original review dates; the updated Astra and Sol input bounds are noted in the dated report.

**Reviewed snapshot (2026-12-10):** For Gemini 4 Carbon cached estimates, require at least 4,096 total input tokens and 2,050 input tokens billed at the uncached rate, as documented for [GenerateContent](https://aistudio.google.com/docs/caching?generate-content=true#implicit-caching) and [Interactions](https://aistudio.google.com/docs/caching#limitations). These are necessary checks, not a cache-hit or shared-prefix prediction. For usage-based estimates, supply the provider’s reported cached count together with the corresponding total billable input, not a hoped-for cache hit. Uncached estimates work as before. The JSON catalog carries machine-readable limits; CSV columns are unchanged, with the rules in the rate note. A rate with requires_cache_limits: true in JSON must have the corresponding cache_limits policy, and vice versa. CSV-only exports are descriptive; keep the exported catalog.json for reproducible quotes. The JSON diff reports a rate's policy changes in the optional cache_limits field inside its usual before/after values.

**Latest reviewed snapshot (2026-12-12):** Claude Haiku 5.5 standard Claude API quotes now require at least 512 cached input tokens when claiming any cache reads, based on [Anthropic's cache limitations](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#cache-limitations). This lower bound does not guarantee a cache hit. Token rates are unchanged. The JSON `cached-prefix` policy records only the minimum cached tokens; the older total/uncached policy still requires both positive minima.

## Try it

Requires Python 3.11+. The catalog and estimator need no runtime dependencies, provider accounts, API keys, or network access. Cloning needs network access, and pip may download the build tools. For a repeatable catalog snapshot, use the same checked-out commit and keep its exported JSON.

    git clone https://github.com/Foxy9795/open-ai-intelligence-hub.git
    cd open-ai-intelligence-hub
    python -m pip install .
    oaih validate
    oaih quote gpt-6.2-sol --input 50000 --cached-input 10000 --output 1000
    oaih export ./exports
    oaih report daily
    oaih serve --port 8765

Reports default to today's UTC date. To reproduce a dated report, pass `--as-of`
with a date at or after the checked-out catalog's snapshot date, such as
`oaih report daily --as-of 2026-12-10` for the 2026-12-10 snapshot.

Already have a checkout on an offline machine? Run the CLI from the repository root without installing it. For example:

    python -m open_ai_intelligence_hub.cli validate
    python -m open_ai_intelligence_hub.cli report daily

That estimate is **USD 0.091** in the bundled snapshot. It uses 40,000 uncached input, 10,000 cached input, and 1,000 output tokens. Unsupported rates fail explicitly. Always check live rates before making billing decisions.

    from open_ai_intelligence_hub import load_snapshot, quote
    print(quote(load_snapshot(), "claude-sonnet-5-5", 50000, 1000)["estimated_usd"])

The API binds to 127.0.0.1. Try GET /v1/models?provider=anthropic, GET /v1/rates, GET /v1/sources, or GET /v1/quote?model=gpt-6.2-sol&input=50000&output=1000. Do not expose it as a production server.

## Capabilities

- **llm-price-tracker / LLMCostKit:** dated, source-linked per-request token bands; compare snapshots to review cost changes; compute exact decimal estimates.
- **open-ai-benchmarks:** separate suite, metric and harness from a model. Do not synthesize unsourced scores or pool incompatible tests.
- **ai-tools-database:** links to upstream tools and APIs with normalized standalone tables.

[OpenRouter’s catalog](https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties) and [LiteLLM’s pricing map](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json) already cover many more models. The distinction here is dated primary-source evidence, reproducible budget calculations and a reviewable diff. This does not establish uniqueness.

## Reports and testing

    oaih report weekly --baseline prior.json --as-of YYYY-MM-DD
    oaih impact --repo OWNER/NAME --month YYYY-MM
    python -B -m unittest discover -s tests -v

No prior snapshot means “unknown change”, not “no change”. GitHub Actions can render daily/weekly approved-data reports and a monthly public GitHub impact report. Workflows do not scrape rates, approve changes, or contact third parties. Impact output distinguishes release asset counts, monthly merges, outside contributor **accounts**, and unmeasured values. Release downloads are not repo views, clones, users, or package registry downloads.

[Architecture](docs/architecture.md) · [Research plan](docs/research-plan.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

MIT for original code and docs. Catalog facts link to sources; upstream docs, trademarks and benchmark materials retain their own rights. No affiliate links, sponsored rankings or tracking.
