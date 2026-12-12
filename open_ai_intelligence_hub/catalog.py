"""Validate observations, price a single request, and diff snapshots."""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from importlib.resources import files
from io import StringIO
import json
from pathlib import Path
from urllib.parse import urlsplit

SECTIONS = ("sources", "models", "rates", "apis", "benchmarks", "tools")
ONE_MILLION = Decimal(1_000_000)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate snapshot JSON key: {key!r}")
        result[key] = value
    return result


def load_snapshot(path: Path | str | None = None):
    item = Path(path) if path is not None else files(__package__).joinpath("data/catalog.json")
    data = json.loads(item.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    validate(data)
    return data


def _token_count(value, field):
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a nonnegative integer")
    return value


def _rate(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("rates must be decimal strings or null")
    try:
        d = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal rate") from exc
    if not d.is_finite() or d < 0:
        raise ValueError("rate must be finite and nonnegative")
    return d


def _required_text(row, field):
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value


def _model_limits(model):
    limits = []
    for field in ("context_tokens", "max_output_tokens"):
        value = _token_count(model.get(field), field)
        if value == 0:
            raise ValueError(f"{field} must be a positive integer")
        limits.append(value)
    separate = model.get("separate_input_limit")
    if type(separate) is not bool:
        raise ValueError("separate_input_limit must be a boolean")
    return limits[0], limits[1], separate


def validate(data):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("unsupported snapshot schema_version")
    try:
        snap_date = date.fromisoformat(data["snapshot_date"])
        index = {}
        for section in SECTIONS:
            section_rows = data[section]
            if not isinstance(section_rows, list):
                raise ValueError(f"{section} must be a list")
            index[section] = {}
            for row in section_rows:
                key = row["id"]
                if not isinstance(key, str) or not key or key in index[section]:
                    raise ValueError(f"invalid or duplicate ID in {section}")
                index[section][key] = row
        for row in data["sources"]:
            _required_text(row, "title")
            u = urlsplit(row["url"])
            if u.scheme != "https" or not u.hostname or u.username or u.password:
                raise ValueError("invalid HTTPS source URL")
            if date.fromisoformat(row["checked"]) > snap_date:
                raise ValueError("source observation is newer than snapshot")
        for section in SECTIONS[1:]:
            for row in data[section]:
                ids = row["source_ids"]
                if not isinstance(ids, list) or not ids or not set(ids) <= index["sources"].keys():
                    raise ValueError(f"unresolvable source for {row['id']}")
        for row in data["models"]:
            _required_text(row, "provider")
            _model_limits(row)
        declared_limits = set()
        bands = {}
        for row in data["rates"]:
            if "cache_limits" in row:
                raise ValueError("cache_limits belong to the snapshot, not a rate row")
            if "requires_cache_limits" in row:
                if row["requires_cache_limits"] is not True:
                    raise ValueError("requires_cache_limits must be true when present")
                declared_limits.add(row["id"])
            if row["model_id"] not in index["models"] or row["unit"] != "USD_per_1M_tokens":
                raise ValueError("invalid model or rate unit")
            lower = _token_count(row["min_input_tokens"], "min_input_tokens")
            upper = _token_count(row["max_input_tokens"], "max_input_tokens")
            if lower > upper:
                raise ValueError("reversed rate band")
            key = (row["model_id"], row["tier"])
            for lo, hi in bands.setdefault(key, []):
                if lower <= hi and lo <= upper:
                    raise ValueError("overlapping rate bands")
            bands[key].append((lower, upper))
            for price in ("input", "output", "cached_input"):
                if _rate(row[price]) is None and price != "cached_input":
                    raise ValueError("input/output price cannot be null")
        cache_limits = data.get("cache_limits", {})
        if not isinstance(cache_limits, dict):
            raise ValueError("cache_limits must be a mapping")
        total_field, uncached_field = "min_total_input_tokens", "min_uncached_input_tokens"
        cached_field = "min_cached_input_tokens"
        for rate_id, limits in cache_limits.items():
            rate = index["rates"].get(rate_id)
            if rate is None or rate["cached_input"] is None:
                raise ValueError("cache_limits require a rate with cached pricing")
            if not isinstance(limits, dict):
                raise ValueError("cache_limits must be a policy mapping")
            if "policy" in limits:
                if limits["policy"] != "cached-prefix":
                    raise ValueError("unknown cache_limits policy")
                if set(limits) != {"policy", cached_field}:
                    raise ValueError("cached-prefix policy requires only a cached minimum")
                fields = (cached_field,)
            else:
                if set(limits) != {total_field, uncached_field}:
                    raise ValueError("cache_limits require both total and uncached token minima")
                fields = (total_field, uncached_field)
            for field in fields:
                value = _token_count(limits[field], field)
                if not 0 < value <= rate["max_input_tokens"]:
                    raise ValueError(f"cache_limits {field} must be positive and within the rate band maximum")
        if cache_limits.keys() != declared_limits:
            raise ValueError("requires_cache_limits and cache_limits must name the same rates")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"malformed snapshot: {exc}") from exc


def source_urls(snapshot, row):
    sources = {x["id"]: x for x in snapshot["sources"]}
    return [sources[k]["url"] for k in row["source_ids"]]


def quote(snapshot, model_id, input_tokens, output_tokens, cached_input_tokens=0, tier="standard"):
    """Quote one request. Input includes, rather than adds to, cached input."""
    total_in = _token_count(input_tokens, "input_tokens")
    out = _token_count(output_tokens, "output_tokens")
    cached = _token_count(cached_input_tokens, "cached_input_tokens")
    if cached > total_in:
        raise ValueError("cached input is a subset of total input")
    models = {m["id"]: m for m in snapshot["models"]}
    model = models.get(model_id)
    if model is None:
        raise ValueError(f"unknown model: {model_id}")
    context, max_output, separate = _model_limits(model)
    context_used = total_in if separate else total_in + out
    if out > max_output or context_used > context:
        raise ValueError("request exceeds catalog context or output limits")
    rate = next((r for r in snapshot["rates"] if r["model_id"] == model_id
                 and r["tier"] == tier and r["min_input_tokens"] <= total_in <= r["max_input_tokens"]), None)
    if rate is None:
        raise ValueError("no verified rate for this tier and input band")
    cache_rate = _rate(rate["cached_input"])
    if cached and cache_rate is None:
        raise ValueError("cached-input price unavailable")
    cache_limits = snapshot.get("cache_limits", {}).get(rate["id"])
    if cached and cache_limits is not None:
        if cache_limits.get("policy") == "cached-prefix":
            cached_floor = cache_limits["min_cached_input_tokens"]
            if cached < cached_floor:
                raise ValueError(f"cached-input pricing requires at least {cached_floor} cached input tokens")
        else:
            total_floor = cache_limits["min_total_input_tokens"]
            uncached_floor = cache_limits["min_uncached_input_tokens"]
            if total_in < total_floor:
                raise ValueError(f"cached-input pricing requires at least {total_floor} total input tokens")
            if total_in - cached < uncached_floor:
                raise ValueError(f"cached-input pricing requires at least {uncached_floor} uncached input tokens")
    usd = ((total_in-cached)*_rate(rate["input"]) + out*_rate(rate["output"])
           + cached*(cache_rate or Decimal(0)))/ONE_MILLION
    return {"snapshot_date": snapshot["snapshot_date"], "model_id": model_id, "rate_id": rate["id"],
            "input_tokens": total_in, "output_tokens": out, "cached_input_tokens": cached,
            "estimated_usd": format(usd, "f"), "sources": source_urls(snapshot,rate),
            "excludes": ["cache writes/storage", "tool/grounding charges", "taxes", "contracts"]}


def _diff_rows(snapshot, section):
    if section != "rates":
        return {row["id"]: row for row in snapshot[section]}
    limits = snapshot.get("cache_limits", {})
    rows = {}
    for row in snapshot["rates"]:
        item = {key: value for key, value in row.items() if key != "requires_cache_limits"}
        if row["id"] in limits:
            item["cache_limits"] = limits[row["id"]]
        rows[row["id"]] = item
    return rows


def changes(previous, current):
    """Ignore re-verification dates, but report added/removed/field-level changes."""
    if date.fromisoformat(previous["snapshot_date"]) > date.fromisoformat(current["snapshot_date"]):
        raise ValueError("baseline must not be newer than current snapshot")
    result = []
    for section in SECTIONS:
        old = _diff_rows(previous, section)
        new = _diff_rows(current, section)
        for key in sorted(old.keys() | new.keys()):
            before, after = old.get(key), new.get(key)
            if before is None or after is None:
                result.append({"section":section,"id":key,"kind":"added" if before is None else "removed",
                               "before":before,"after":after})
                continue
            fields = {k:{"before":before.get(k),"after":after.get(k)} for k in sorted(before.keys() | after.keys())
                      if k != "checked" and before.get(k) != after.get(k)}
            if fields:
                result.append({"section":section,"id":key,"kind":"changed","fields":fields})
    return result


def csv_text(snapshot, section):
    if section not in SECTIONS:
        raise ValueError(f"unknown table: {section}")
    items = snapshot[section]
    hidden = {"requires_cache_limits"} if section == "rates" else set()
    fieldnames = ["id"] + sorted({field for row in items for field in row} - {"id"} - hidden)
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in items:
        writer.writerow({k:json.dumps(v,separators=(",",":")) if isinstance(v,(list,dict)) else v
                         for k,v in row.items() if k not in hidden})
    return out.getvalue()
