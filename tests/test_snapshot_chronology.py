"""Regression tests for snapshot dates accepted in more than one ISO form."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from open_ai_intelligence_hub.catalog import SECTIONS, changes, load_snapshot


def fixture_file(directory, name, snapshot_date):
    path = directory / name
    rows = {section: [] for section in SECTIONS}
    path.write_text(json.dumps(dict(rows, schema_version=1, snapshot_date=snapshot_date)),
                    encoding="utf-8")
    return path


CASES = (
    # ISO week 1 starts in the previous calendar year.
    ("2030-01-01", "20300101", True),
    ("2030-01-01", "2030-W01-2", True),
    ("20300101", "2030-W01-2", True),
    ("2030-01-01", "2030-W01-1", True),
    ("2030-01-01", "2029-12-31", True),
    ("20300101", "2030-01-02", False),
    ("2030-01-01", "2030-01-02", False),
)


class SnapshotChronologyTests(unittest.TestCase):
    def test_loaded_snapshot_dates_keep_their_spelling_but_compare_as_dates(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for current_date, baseline_date, accept in CASES:
                with self.subTest(current=current_date, baseline=baseline_date):
                    current = load_snapshot(fixture_file(directory, "current.json", current_date))
                    baseline = load_snapshot(fixture_file(directory, "baseline.json", baseline_date))
                    self.assertEqual(current["snapshot_date"], current_date)
                    self.assertEqual(baseline["snapshot_date"], baseline_date)
                    if accept:
                        self.assertEqual(changes(baseline, current), [])
                    else:
                        with self.assertRaisesRegex(ValueError, "baseline must not be newer"):
                            changes(baseline, current)

    def test_weekly_cli_rejects_only_newer_baselines(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for current_date, baseline_date, accept in CASES:
                with self.subTest(current=current_date, baseline=baseline_date):
                    current = fixture_file(directory, "current.json", current_date)
                    baseline = fixture_file(directory, "baseline.json", baseline_date)
                    result = subprocess.run(
                        [sys.executable, "-B", "-m", "open_ai_intelligence_hub.cli",
                         "--snapshot", str(current), "report", "weekly",
                         "--as-of", "2030-01-02", "--baseline", str(baseline)],
                        cwd=Path(__file__).resolve().parents[1], capture_output=True,
                        text=True, encoding="utf-8", timeout=20, check=False,
                    )
                    if accept:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(f"Compared with approved snapshot **{baseline_date}**.",
                                      result.stdout)
                        self.assertIn("No catalog changes between the two supplied snapshots.",
                                      result.stdout)
                    else:
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self.assertIn("baseline must not be newer", result.stderr)
                        self.assertEqual(result.stdout, "")
