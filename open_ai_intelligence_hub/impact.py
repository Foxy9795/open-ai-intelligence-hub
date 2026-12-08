"""Small, bounded public GitHub impact collector; unknown is never zero."""
from datetime import date, datetime, timezone
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = "https://api.github.com"
REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")


def github(path):
    req = Request(ROOT + path, headers={"Accept":"application/vnd.github+json",
                   "User-Agent":"open-ai-intelligence-hub/0.1"})
    with urlopen(req, timeout=15) as res:
        return json.load(res)


def month_bounds(month):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}",month):
        raise ValueError("month must use YYYY-MM")
    start = date.fromisoformat(month+"-01")
    end = date(start.year+1,1,1) if start.month==12 else date(start.year,start.month+1,1)
    return start.isoformat(), end.isoformat()


def collect(repo, month, fetch=github, page_cap=10, observed_at=None):
    if not REPO.fullmatch(repo):
        raise ValueError("repository must be owner/name")
    if type(page_cap) is not int or not 1 <= page_cap <= 50:
        raise ValueError("page cap must be 1–50")
    start,end = month_bounds(month)
    stamp = datetime.now(timezone.utc) if observed_at is None else observed_at
    if not isinstance(stamp, datetime) or stamp.utcoffset() is None:
        raise ValueError("observed_at must be a timezone-aware datetime")
    stamp = stamp.astimezone(timezone.utc)
    observed_date = stamp.date().isoformat()
    if observed_date < start:
        raise ValueError("requested reporting month has not started in UTC")
    base = "/repos/" + repo
    metadata = fetch(base)
    if metadata.get("private") is not False:
        raise ValueError("impact command accepts public GitHub repositories only")
    notes = []

    def pages(path, extra="", cutoff=None):
        values = []
        for i in range(1,page_cap+1):
            batch = fetch(f"{base}/{path}?per_page=100&page={i}{extra}")
            if not isinstance(batch,list):
                raise ValueError("expected list from Github API")
            values.extend(batch)
            if len(batch) < 100 or (cutoff and batch[-1]["updated_at"][:10] < cutoff):
                return values
        notes.append(f"{path}: page cap reached; metrics omitted rather than undercounted.")
        return None

    def safe(fn, label):
        try:
            return fn()
        except (OSError, HTTPError, URLError, ValueError, KeyError, TypeError):
            notes.append(f"{label}: collection failed; metrics omitted.")
            return None

    releases = safe(lambda:pages("releases"),"release assets")
    pulls = safe(lambda:pages("pulls","&state=closed&sort=updated&direction=desc",start),"pull requests")
    monthly = None if pulls is None else [p for p in pulls if p.get("merged_at")
                                         and start <= p["merged_at"][:10] < end]
    external = None if monthly is None else {
        p["user"]["login"] for p in monthly if p.get("user") and p["user"].get("type")=="User"
        and p["user"]["login"].lower()!=repo.split("/")[0].lower()
        and p.get("author_association") not in {"OWNER","MEMBER","COLLABORATOR",None}
    }
    download_rows = None if releases is None else safe(lambda:[
        {"name":a["name"],"count":a["download_count"],"url":a["url"]}
        for rel in releases if rel.get("draft") is False
        for a in rel["assets"]],"release asset counts")
    return {"repo":metadata["full_name"],"month":month,"observed_at":stamp.isoformat(),
            "is_partial_month":observed_date<end,
            "stars":metadata.get("stargazers_count"),"forks":metadata.get("forks_count"),
            "merged_pull_requests":None if monthly is None else len(monthly),
            "external_contributor_accounts":None if external is None else len(external),
            "release_asset_downloads_cumulative":None if download_rows is None else sum(a["count"] for a in download_rows),
            "release_assets":download_rows,"monthly_registry_downloads":None,"dependent_repositories":None,
            "sources":[ROOT+base,ROOT+base+"/pulls",ROOT+base+"/releases"],
            "notes":notes+["Release asset counts are cumulative snapshots, not monthly registry downloads.",
                         "External contributor accounts use GitHub author association; the count is not an identity or eligibility claim.",
                         "Dependent repositories and registry downloads are not collected by this connector."]}


def impact_markdown(report):
    label = "partial month" if report["is_partial_month"] else "closed month"
    lines = [f"# GitHub impact: {report['repo']}", "", f"Month: {report['month']} ({label})",
             f"Observed: {report['observed_at']}", ""]
    for k in ("stars","forks","merged_pull_requests","external_contributor_accounts",
              "release_asset_downloads_cumulative","monthly_registry_downloads","dependent_repositories"):
        lines.append(f"- **{k.replace('_',' ').capitalize()}:** {report[k] if report[k] is not None else 'not measured'}")
    lines += ["","## Scope",*[f"- {n}" for n in report["notes"]],"","## Sources",*[f"- {x}" for x in report["sources"]]]
    return "\n".join(lines)+"\n"
