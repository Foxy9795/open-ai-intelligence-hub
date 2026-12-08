import copy
from datetime import datetime, timezone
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
        self.assertEqual(len(self.data["models"]),7)
        self.assertEqual(len(self.data["rates"]),11)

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

    def test_provenance_required(self):
        d=copy.deepcopy(self.data)
        d["rates"][0]["source_ids"]=["unknown"]
        with self.assertRaisesRegex(ValueError,"unresolvable"):
            validate(d)

    def test_diff_not_recheck(self):
        d=copy.deepcopy(self.data)
        d["snapshot_date"]="2026-12-09"
        d["sources"][0]["checked"]="2026-12-09"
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

    def test_no_fabricated_zeros_on_failure_or_cap(self):
        def get(path):
            if "/pulls?" in path:return [{"updated_at":"2026-12-08"}]*100
            if "/releases?" in path:raise OSError("no data")
            return {"full_name":"owner/project","private":False}
        d=collect("owner/project","2026-12",get,page_cap=1)
        self.assertIsNone(d["merged_pull_requests"])
        self.assertIsNone(d["release_asset_downloads_cumulative"])
        self.assertIn("not measured",impact_markdown(d))
