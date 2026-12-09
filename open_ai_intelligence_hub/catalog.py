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


def load_snapshot(path: Path | str | None = None):
    item = Path(path) if path is not None else files(__package__).joinpath("data/catalog.json")
    data = json.loads(item.read_text(encoding="utf-8"))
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
        bands = {}
        for row in data["rates"]:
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
    usd = ((total_in-cached)*_rate(rate["input"]) + out*_rate(rate["output"])
           + cached*(cache_rate or Decimal(0)))/ONE_MILLION
    return {"snapshot_date": snapshot["snapshot_date"], "model_id": model_id, "rate_id": rate["id"],
            "input_tokens": total_in, "output_tokens": out, "cached_input_tokens": cached,
            "estimated_usd": format(usd, "f"), "sources": source_urls(snapshot,rate),
            "excludes": ["cache writes/storage", "tool/grounding charges", "taxes", "contracts"]}


def changes(previous, current):
    """Ignore re-verification dates, but report added/removed/field-level changes."""
    if date.fromisoformat(previous["snapshot_date"]) > date.fromisoformat(current["snapshot_date"]):
        raise ValueError("baseline must not be newer than current snapshot")
    result = []
    for section in SECTIONS:
        old = {r["id"]: r for r in previous[section]}
        new = {r["id"]: r for r in current[section]}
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
    fieldnames = ["id"] + sorted({field for row in items for field in row} - {"id"})
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in items:
        writer.writerow({k:json.dumps(v,separators=(",",":")) if isinstance(v,(list,dict)) else v
                         for k,v in row.items()})
    return out.getvalue()
