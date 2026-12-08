"""Generate transparent daily or weekly report text from approved snapshots."""
from datetime import date
from .catalog import SECTIONS, changes


def research_markdown(current, period, as_of, previous=None):
    day = date.fromisoformat(as_of)
    if day < date.fromisoformat(current["snapshot_date"]):
        raise ValueError("report date cannot precede snapshot")
    age = (day-date.fromisoformat(current["snapshot_date"])).days
    lines = [f"# {period.title()} AI intelligence | {as_of}", "",
             f"Catalog snapshot: **{current['snapshot_date']}** ({age} days old).",
             "This report summarizes reviewed local data; generation does not re-verify live prices.", "",
             "## Coverage", ""]
    for part in SECTIONS:
        lines.append(f"- {part.title()}: {len(current[part])}")
    lines += ["","## Observed changes",""]
    if previous is None:
        lines.append("No prior approved snapshot provided; changes are unknown, not zero.")
    else:
        delta = changes(previous,current)
        lines.append(f"Compared with approved snapshot **{previous['snapshot_date']}**.")
        lines.extend(f"- {d['kind'].title()} `{d['section']}/{d['id']}`" +
                     (": " + ", ".join(d["fields"]) if "fields" in d else "") for d in delta)
        if not delta:
            lines.append("No catalog changes between the two supplied snapshots. No claim about unreviewed upstream changes.")
    lines += ["","## Source review",""]
    for s in current["sources"]:
        checked = date.fromisoformat(s["checked"])
        state = " (review due)" if (day-checked).days > 7 else ""
        lines.append(f"- [{s['title']}]({s['url']}) | last reviewed {s['checked']}{state}")
    return "\n".join(lines)+"\n"
