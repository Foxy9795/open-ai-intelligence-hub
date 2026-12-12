import copy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from open_ai_intelligence_hub.catalog import changes, csv_text, load_snapshot, quote, validate
from open_ai_intelligence_hub.impact import collect, impact_markdown, month_bounds
from open_ai_intelligence_hub.report import research_markdown
from open_ai_intelligence_hub.server import build_server


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.data=load_snapshot()

    def test_seed_sections(self):
        self.assertEqual(len(self.data["models"]),8)
        self.assertEqual(len(self.data["rates"]),12)

    def test_carbon_standard_implicit_reads_and_synchronous_limits(self):
        model = "gemini-4-carbon"
        self.assertEqual(quote(self.data, model, 100_000, 2_000, 10_000)["estimated_usd"], "0.402")
        self.assertEqual(quote(self.data, model, 983_040, 65_536)["estimated_usd"], "5.24288")
        self.assertEqual(quote(self.data, model, 1_048_576, 0)["estimated_usd"], "4.194304")
        for input_tokens, output_tokens in ((983_041, 65_536), (1, 65_537), (1_048_577, 0)):
            with self.subTest(input_tokens=input_tokens, output_tokens=output_tokens):
                with self.assertRaisesRegex(ValueError, "limits"):
                    quote(self.data, model, input_tokens, output_tokens)
        with self.assertRaisesRegex(ValueError, "subset"):
            quote(self.data, model, 100, 0, 101)
        for tier in ("free", "batch", "flex", "priority"):
            with self.subTest(tier=tier):
                with self.assertRaisesRegex(ValueError, "no verified rate"):
                    quote(self.data, model, 100, 1, tier=tier)

    def test_carbon_cache_quote_checks_necessary_input_bounds(self):
        model = "gemini-4-carbon"
        for total, cached, message in ((4_095, 4_095, "4096 total"),
                                       (4_096, 4_096, "2050 uncached"),
                                       (10_000, 7_951, "2050 uncached")):
            with self.subTest(total=total, cached=cached):
                with self.assertRaisesRegex(ValueError, message):
                    quote(self.data, model, total, 0, cached)
        for total, cached, estimate in ((4_095, 0, "0.01638"),
                                        (4_096, 0, "0.016384"),
                                        (10_000, 7_950, "0.00979"),
                                        (10_000, 7_949, "0.0097938")):
            with self.subTest(total=total, cached=cached):
                self.assertEqual(quote(self.data, model, total, 0, cached)["estimated_usd"], estimate)
        self.assertEqual(quote(self.data, "gpt-6.2-sol", 2_048, 0, 1_024)["estimated_usd"], "0.0021504")

    def test_haiku_cached_quote_respects_prefix_floor_and_rate_band(self):
        model = "claude-haiku-5-5"
        source = "https://platform.claude.com/docs/en/build-with-claude/prompt-caching#cache-limitations"
        for total, cached in ((1, 1), (511, 511), (512, 1), (100_001, 511)):
            with self.subTest(total=total, cached=cached):
                with self.assertRaisesRegex(ValueError, "512 cached"):
                    quote(self.data, model, total, 0, cached)
        for total, cached, band, estimate in (
            (1, 0, "short", "0.0000001"),
            (511, 0, "short", "0.0000511"),
            (512, 512, "short", "0.00000512"),
            (513, 512, "short", "0.00000522"),
            (100_000, 512, "short", "0.00995392"),
            (100_001, 512, "long", "0.0497701"),
        ):
            with self.subTest(total=total, cached=cached):
                result = quote(self.data, model, total, 0, cached)
                self.assertEqual(result["rate_id"], f"{model}/standard-{band}")
                self.assertEqual(result["estimated_usd"], estimate)
                self.assertIn(source, result["sources"])

    def test_sonnet_cached_quote_respects_documented_prefix_floor(self):
        model = "claude-sonnet-5-5"
        with self.assertRaisesRegex(ValueError, "512 cached"):
            quote(self.data, model, 50_000, 1_000, 511)
        result = quote(self.data, model, 50_000, 1_000, 512)
        self.assertEqual(result["rate_id"], f"{model}/standard")
        self.assertEqual(result["estimated_usd"], "0.1090272")
        self.assertIn(
            "https://platform.claude.com/docs/en/build-with-claude/prompt-caching#cache-limitations",
            result["sources"],
        )
        self.assertEqual(quote(self.data, model, 50_000, 1_000)["estimated_usd"], "0.11")

    def test_cached_prefix_policy_keeps_legacy_validation_strict(self):
        haiku = "claude-haiku-5-5/standard-short"
        carbon = "gemini-4-carbon/standard"
        malformed = (
            (haiku, {"policy": "typo"}, "unknown cache_limits policy"),
            (haiku, {"policy": None}, "unknown cache_limits policy"),
            (haiku, {"min_uncached_input_tokens": 0}, "requires only a cached minimum"),
            (haiku, {"min_total_input_tokens": 512}, "requires only a cached minimum"),
            (haiku, {"min_cached_input_tokens": False}, "nonnegative integer"),
            (haiku, {"min_cached_input_tokens": 0}, "min_cached_input_tokens must be positive"),
            (haiku, {"min_cached_input_tokens": 100_001}, "rate band maximum"),
            (carbon, {"min_uncached_input_tokens": 0}, "min_uncached_input_tokens must be positive"),
        )
        for rate_id, edits, message in malformed:
            with self.subTest(rate_id=rate_id, edits=edits):
                data = copy.deepcopy(self.data)
                data["cache_limits"][rate_id].update(edits)
                with self.assertRaisesRegex(ValueError, message):
                    validate(data)
        validate(self.data)
        before = copy.deepcopy(self.data)
        del before["cache_limits"][haiku]
        next(row for row in before["rates"] if row["id"] == haiku).pop("requires_cache_limits")
        self.assertIn("not recorded -> 512 cached input tokens",
                      research_markdown(self.data, "daily", self.data["snapshot_date"], before))

    def test_cache_limits_appear_in_policy_only_diffs_and_reports(self):
        rate_id = "gemini-4-carbon/standard"
        with_policy = copy.deepcopy(self.data)
        before = copy.deepcopy(with_policy)
        del before["cache_limits"][rate_id]
        next(row for row in before["rates"] if row["id"] == rate_id).pop("requires_cache_limits")
        after = copy.deepcopy(with_policy)
        after["cache_limits"][rate_id]["min_uncached_input_tokens"] = 2_051
        for old, new, text in (
            (before, with_policy, "not recorded -> 4,096 total / 2,050 uncached"),
            (with_policy, after, "2,050 uncached input tokens -> 4,096 total / 2,051 uncached"),
            (after, before, "2,051 uncached input tokens -> not recorded"),
        ):
            with self.subTest(text=text):
                self.assertEqual(changes(old, new), [{
                    "section": "rates", "id": rate_id, "kind": "changed",
                    "fields": {"cache_limits": {
                        "before": old.get("cache_limits", {}).get(rate_id),
                        "after": new.get("cache_limits", {}).get(rate_id),
                    }},
                }])
                self.assertIn(text, research_markdown(new, "daily", new["snapshot_date"], old))
        self.assertEqual(changes(with_policy, copy.deepcopy(with_policy)), [])
        self.assertIn("No catalog changes", research_markdown(with_policy, "daily",
                      with_policy["snapshot_date"], copy.deepcopy(with_policy)))

    def test_duplicate_snapshot_json_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.json"
            original = json.dumps(self.data)
            payloads = (
                original[:-1] + ', "cache_limits": {}}',
                original.replace('"min_uncached_input_tokens": 2050',
                                 '"min_uncached_input_tokens": 2050, "min_uncached_input_tokens": 1'),
            )
            for payload in payloads:
                self.assertNotEqual(payload, original)
                path.write_text(payload, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "duplicate snapshot JSON key"):
                    load_snapshot(path)
            path.write_text(original, encoding="utf-8")
            self.assertEqual(load_snapshot(path), self.data)

    def test_cache_limits_require_exact_bidirectional_declaration(self):
        for action in ("drop-mapping", "drop-marker", "false-marker", "numeric-marker"):
            with self.subTest(action=action):
                malformed = copy.deepcopy(self.data)
                rate = next(row for row in malformed["rates"] if row["id"] == "gemini-4-carbon/standard")
                if action == "drop-mapping":
                    del malformed["cache_limits"]
                elif action == "drop-marker":
                    del rate["requires_cache_limits"]
                else:
                    rate["requires_cache_limits"] = False if action == "false-marker" else 1
                with self.assertRaisesRegex(ValueError, "requires_cache_limits"):
                    validate(malformed)
        retired = copy.deepcopy(self.data)
        rate_id = "gemini-4-carbon/standard"
        next(row for row in retired["rates"] if row["id"] == rate_id).pop("requires_cache_limits")
        del retired["cache_limits"][rate_id]
        validate(retired)
        self.assertNotIn("requires_cache_limits", csv_text(self.data, "rates"))

    def test_packaged_csv_matches_validated_catalog(self):
        from open_ai_intelligence_hub.catalog import SECTIONS

        data_dir = Path(__file__).resolve().parents[1] / "open_ai_intelligence_hub" / "data"
        for section in SECTIONS:
            with self.subTest(section=section):
                self.assertEqual((data_dir / f"{section}.csv").read_text(encoding="utf-8"),
                                 csv_text(self.data, section).replace("\r\n", "\n"))

    def test_exact_decimal_and_cached_subset(self):
        r=quote(self.data,"gpt-6.2-sol",50000,1000,10000)
        self.assertEqual(r["estimated_usd"],"0.091")
        self.assertTrue(r["sources"])
        with self.assertRaisesRegex(ValueError,"subset"):
            quote(self.data,"gpt-6.2-sol",1,0,2)

    def test_rate_boundaries(self):
        for model,boundary in (("gpt-6.2-astra",272000),("gpt-6.2-sol",272000),
                               ("claude-haiku-5-5",100000),("gemini-3.1-pro-preview",200000)):
            self.assertTrue(quote(self.data,model,boundary,1)["rate_id"].endswith("-short"))
            self.assertTrue(quote(self.data,model,boundary+1,1)["rate_id"].endswith("-long"))

    def test_limit_models(self):
        quote(self.data,"gemini-3.1-pro-preview",1048576,65536)
        with self.assertRaisesRegex(ValueError,"limits"):
            quote(self.data,"gpt-6.2-sol",1050000,1)
        with self.assertRaisesRegex(ValueError,"limits"):
            quote(self.data,"gemini-3.1-pro-preview",1,65537)

    def test_no_unverified_tier(self):
        with self.assertRaisesRegex(ValueError,"no verified rate"):
            quote(self.data,"gpt-6.2-sol",1,1,tier="fast")
        with self.assertRaisesRegex(ValueError,"nonnegative"):
            quote(self.data,"gpt-6.2-sol",-1,1)

    def test_invalid_and_overlapping_prices(self):
        d=copy.deepcopy(self.data)
        d["rates"][0]["input"]="NaN"
        with self.assertRaisesRegex(ValueError,"finite"):
            validate(d)
        d=copy.deepcopy(self.data)
        d["rates"][1]["min_input_tokens"]=0
        with self.assertRaisesRegex(ValueError,"overlapping"):
            validate(d)

    def test_rejects_missing_or_malformed_model_fields(self):
        for field, value in (("provider", " "), ("context_tokens", True),
                             ("context_tokens", 0), ("max_output_tokens", "128000"),
                             ("max_output_tokens", -1), ("separate_input_limit", "false")):
            with self.subTest(field=field, value=value):
                d=copy.deepcopy(self.data)
                d["models"][0][field]=value
                with self.assertRaisesRegex(ValueError,field):
                    validate(d)
        for field in ("provider","context_tokens","max_output_tokens","separate_input_limit"):
            with self.subTest(missing=field):
                d=copy.deepcopy(self.data)
                del d["models"][0][field]
                with self.assertRaisesRegex(ValueError,field):
                    validate(d)

    def test_invalid_source_title_fails_before_report(self):
        for value in (" ", None, 47):
            with self.subTest(value=value):
                d=copy.deepcopy(self.data)
                d["sources"][0]["title"]=value
                with self.assertRaisesRegex(ValueError,"title"):
                    validate(d)
        d=copy.deepcopy(self.data)
        del d["sources"][0]["title"]
        with self.assertRaisesRegex(ValueError,"title"):
            validate(d)

    def test_cli_and_server_reject_invalid_custom_snapshot(self):
        d=copy.deepcopy(self.data)
        model=next(row for row in d["models"] if row["id"]=="gpt-6.2-sol")
        model["max_output_tokens"]="128000"
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/"invalid.json"
            file.write_text(json.dumps(d),encoding="utf-8")
            for command in (["validate"], ["serve","--port","0"]):
                with self.subTest(command=command):
                    p=subprocess.run([sys.executable,"-m","open_ai_intelligence_hub.cli",
                                      "--snapshot",str(file),*command],
                                     capture_output=True,text=True,check=False,timeout=5)
                    self.assertEqual(p.returncode,2,p.stderr)
                    self.assertEqual(p.stdout,"")
                    self.assertIn("max_output_tokens",p.stderr)
                    self.assertNotIn("Traceback",p.stderr)
        with self.assertRaisesRegex(ValueError,"max_output_tokens"):
            with build_server(d,0):
                self.fail("server should reject the snapshot before binding")

    def test_provenance_required(self):
        d=copy.deepcopy(self.data)
        d["rates"][0]["source_ids"]=["unknown"]
        with self.assertRaisesRegex(ValueError,"unresolvable"):
            validate(d)

    def test_diff_not_recheck(self):
        d=copy.deepcopy(self.data)
        following_day = (date.fromisoformat(self.data["snapshot_date"]) + timedelta(days=1)).isoformat()
        d["snapshot_date"] = following_day
        d["sources"][0]["checked"] = following_day
        self.assertEqual(changes(self.data,d),[])
        d["rates"][0]["input"]="9.00"
        change=changes(self.data,d)[0]
        self.assertEqual(change["fields"],{"input":{"before":"8.00","after":"9.00"}})

    def test_report_discloses_unknown_baseline_and_staleness(self):
        report=research_markdown(self.data,"weekly","2026-12-16")
        self.assertIn("review due",report)
        self.assertIn("changes are unknown",report)

    def test_export_csv_roundtrip(self):
        import csv, io
        row=next(csv.DictReader(io.StringIO(csv_text(self.data,"rates"))))
        self.assertEqual(row["input"],"8.00")
        self.assertEqual(json.loads(row["source_ids"]),["oa-price","oa-astra"])

    def test_end_to_end_cli_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=subprocess.run([sys.executable,"-m","open_ai_intelligence_hub.cli","export",tmp],
                             capture_output=True,check=False,timeout=5)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(load_snapshot(Path(tmp)/"catalog.json"),self.data)
            self.assertEqual(len(list(Path(tmp).glob("*.csv"))),6)


class APITest(unittest.TestCase):
    def setUp(self):
        self.s=build_server(load_snapshot(),0)
        self.t=Thread(target=self.s.serve_forever,daemon=True)
        self.t.start()
        self.base=f"http://127.0.0.1:{self.s.server_port}"

    def tearDown(self):
        self.s.shutdown()
        self.s.server_close()
        self.t.join()

    def get(self,path):
        with urlopen(self.base+path,timeout=5) as r:
            return json.load(r)

    def test_list_filters_and_cost(self):
        self.assertEqual(len(self.get("/v1/models?provider=anthropic")["items"]),4)
        self.assertEqual(self.get("/v1/quote?model=gpt-6.2-sol&input=50000&output=1000")["estimated_usd"],"0.11")

    def test_malformed_query_and_unknown_route(self):
        for path,code in (("/v1/quote?input=4",400),("/v1/rates?provider=one&provider=two",400),("/missing",404)):
            with self.assertRaises(HTTPError) as e:
                self.get(path)
            self.assertEqual(e.exception.code,code)


class ImpactTest(unittest.TestCase):
    def test_calendar_and_external_scope(self):
        self.assertEqual(month_bounds("2026-12"),("2026-12-01","2027-01-01"))
        rows=[
          {"merged_at":"2026-12-01T00:00:00Z","user":{"type":"User","login":"visitor"},"author_association":"NONE"},
          {"merged_at":"2026-12-02T00:00:00Z","user":{"type":"User","login":"visitor"},"author_association":"NONE"},
          {"merged_at":"2027-01-01T00:00:00Z","user":{"type":"User","login":"outside"},"author_association":"NONE"},
          {"merged_at":"2026-12-03T00:00:00Z","user":{"type":"Bot","login":"robot"},"author_association":"NONE"}]
        def get(path):
            if "/pulls?" in path:return rows
            if "/releases?" in path:return [{"draft":False,"assets":[{"name":"x","download_count":9,"url":"https://example.invalid/x"}]}]
            return {"full_name":"owner/project","private":False,"stargazers_count":3,"forks_count":1}
        d=collect("owner/project","2026-12",get,observed_at=datetime(2026,12,8,tzinfo=timezone.utc))
        self.assertEqual((d["merged_pull_requests"],d["external_contributor_accounts"],d["release_asset_downloads_cumulative"]),(3,1,9))
        self.assertIn("partial month",impact_markdown(d))
        self.assertIsNone(d["dependent_repositories"])

    def test_future_month_fails_before_github_requests(self):
        calls = []

        def fetch(path):
            calls.append(path)
            if "/repos/owner/project/" in path:
                return []
            return {"full_name":"owner/project","private":False}

        # Local dates have already rolled over, but the GitHub reporting month
        # has not begun in UTC.
        ist = timezone(timedelta(hours=5, minutes=30))
        for stamp in (datetime(2026,12,8,tzinfo=timezone.utc),
                      datetime(2027,1,1,0,30,tzinfo=ist)):
            with self.subTest(stamp=stamp):
                with self.assertRaisesRegex(ValueError,"has not started"):
                    collect("owner/project","2027-01",fetch,observed_at=stamp)
                self.assertEqual(calls,[])

    def test_utc_calendar_controls_partial_and_closed_labels(self):
        def fetch(path):
            if "/repos/owner/project/" in path:
                return []
            return {"full_name":"owner/project","private":False}

        ist = timezone(timedelta(hours=5, minutes=30))
        before = collect("owner/project","2026-12",fetch,
                         observed_at=datetime(2027,1,1,0,30,tzinfo=ist))
        self.assertTrue(before["is_partial_month"])
        self.assertEqual(before["observed_at"],"2026-12-31T19:00:00+00:00")
        exact = datetime(2027,1,1,5,30,tzinfo=ist)
        self.assertFalse(collect("owner/project","2026-12",fetch,
                                 observed_at=exact)["is_partial_month"])
        started = collect("owner/project","2027-01",fetch,observed_at=exact)
        self.assertTrue(started["is_partial_month"])
        self.assertEqual(started["merged_pull_requests"],0)

    def test_naive_observation_rejected(self):
        def unexpected(path):
            self.fail("invalid time must not call GitHub")

        with self.assertRaisesRegex(ValueError,"timezone-aware"):
            collect("owner/project","2027-01",unexpected,
                    observed_at=datetime(2027,1,1))

    def test_no_fabricated_zeros_on_failure_or_cap(self):
        def get(path):
            if "/pulls?" in path:return [{"updated_at":"2026-12-08"}]*100
            if "/releases?" in path:raise OSError("no data")
            return {"full_name":"owner/project","private":False}
        d=collect("owner/project","2026-12",get,page_cap=1)
        self.assertIsNone(d["merged_pull_requests"])
        self.assertIsNone(d["release_asset_downloads_cumulative"])
        self.assertIn("not measured",impact_markdown(d))
