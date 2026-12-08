"""Normalize provider usage counters without contacting provider APIs."""
from .catalog import _token_count, quote


def _object(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


def _count(row, key, *, optional=False):
    return _token_count(row.get(key, 0 if optional else None), key)


def quote_usage(snapshot, provider, model_id, usage, tier="standard"):
    """Estimate supported text-token costs from a provider's usage object.

    OpenAI Responses input is inclusive; Claude Messages input is uncached.
    Nonzero cache writes are refused because the catalog has no write prices.
    Other request-level charges are outside the scope of the estimate.
    """
    if provider not in {"openai", "anthropic"}:
        raise ValueError("provider must be openai or anthropic")
    model = next((m for m in snapshot["models"] if m["id"] == model_id), None)
    if model is None or model["provider"] != provider:
        raise ValueError("model does not belong to the selected catalog provider")
    usage = _object(usage, "usage")
    total = _count(usage, "input_tokens")
    output = _count(usage, "output_tokens")
    if provider == "openai":
        details = _object(usage.get("input_tokens_details"), "input_tokens_details")
        cached = _count(details, "cached_tokens")
        writes = _count(details, "cache_write_tokens", optional=True)
        if "total_tokens" in usage and _count(usage, "total_tokens") != total + output:
            raise ValueError("total_tokens disagrees with input_tokens plus output_tokens")
    else:
        cached = _count(usage, "cache_read_input_tokens", optional=True)
        writes = _count(usage, "cache_creation_input_tokens", optional=True)
        creation = usage.get("cache_creation")
        if creation is not None:
            creation = _object(creation, "cache_creation")
            if sum(_token_count(v, k) for k, v in creation.items()) != writes:
                raise ValueError("cache_creation breakdown disagrees with cache_creation_input_tokens")
        total += cached
    if writes:
        raise ValueError("cache-write pricing is not supported; no estimate was produced")
    result = quote(snapshot, model_id, total, output, cached, tier)
    return {**result, "usage_provider": provider}
