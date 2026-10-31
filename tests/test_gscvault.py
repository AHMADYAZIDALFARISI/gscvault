"""Suite QC gsc-vault. Semua HTTP di-mock; tidak ada akses jaringan."""

import json
import os
import stat
import tempfile
import time
import unittest
from datetime import date

from gscvault import analysis
from gscvault.api import GscClient, ROW_LIMIT, encode_site
from gscvault import auth, commands
from gscvault.cli import build_parser
from gscvault.store import Store


def api_row(day, query, page, clicks, impressions=100.0):
    return {
        "keys": [day, query, page],
        "clicks": clicks,
        "impressions": impressions,
        "ctr": clicks / impressions if impressions else 0,
        "position": 3.5,
    }


class FakeClient:
    """Klien palsu: query_all_pages mengembalikan baris per tanggal."""

    def __init__(self, days):
        self.days = days
        self.calls = []

    def list_sites(self):
        return ["https://example.com/"]

    def query_all_pages(self, site, day, search_type="web", row_limit=25000):
        self.calls.append((site, day))
        return list(self.days.get(day, [])), 1


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "test.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()


class TestApiClient(unittest.TestCase):
    def test_pagination_startrow_increments(self):
        chunks = {
            0: [api_row("2026-10-01", "q1", "p1", 5),
                api_row("2026-10-01", "q2", "p2", 3)],
            2: [api_row("2026-10-01", "q3", "p3", 1)],
        }
        seen = []

        def fn(method, url, body):
            seen.append(dict(body))
            return {"rows": chunks.get(body.get("startRow", 0), [])}

        client = GscClient("tok", request_fn=fn)
        rows, pages = client.query_all_pages("https://example.com/",
                                             "2026-10-01", row_limit=2)
        self.assertEqual(len(rows), 3)
        self.assertEqual(pages, 2)
        self.assertEqual([b["startRow"] for b in seen], [0, 2])
        self.assertEqual([b["rowLimit"] for b in seen], [2, 2])

    def test_default_rowlimit_25000(self):
        seen = []

        def fn(method, url, body):
            seen.append(dict(body))
            return {"rows": []}

        client = GscClient("tok", request_fn=fn)
        client.query_day("https://example.com/", "2026-10-01")
        self.assertEqual(seen[0]["rowLimit"], ROW_LIMIT)
        self.assertEqual(ROW_LIMIT, 25000)
        self.assertEqual(seen[0]["dimensions"], ["date", "query", "page"])

    def test_site_url_encoding(self):
        self.assertEqual(encode_site("sc-domain:example.com"),
                         "sc-domain%3Aexample.com")
        self.assertEqual(encode_site("https://example.com/"),
                         "https%3A%2F%2Fexample.com%2F")

    def test_list_sites(self):
        def fn(method, url, body):
            self.assertEqual(method, "GET")
            return {"siteEntry": [{"siteUrl": "https://a.com/"},
                                  {"siteUrl": "sc-domain:b.com"}]}

        client = GscClient("tok", request_fn=fn)
        self.assertEqual(client.list_sites(),
                         ["https://a.com/", "sc-domain:b.com"])


class TestStore(StoreCase):
    def test_upsert_dedupe(self):
        rows = [api_row("2026-10-01", "q1", "p1", 5),
                api_row("2026-10-01", "q2", "p2", 3)]
        self.store.upsert_rows("s", "web", rows)
        self.store.upsert_rows("s", "web", rows)
        agg = self.store.aggregate("s", "web", "2026-10-01", "2026-10-01")
        self.assertEqual(len(agg), 2)
        self.assertEqual(agg[("q1", "p1")]["clicks"], 5)

    def test_upsert_ignores_malformed_keys(self):
        bad = [{"keys": ["2026-10-01", "only-two"], "clicks": 1}]
        n = self.store.upsert_rows("s", "web", bad)
        self.assertEqual(n, 0)
        self.assertEqual(self.store.date_range("s")["rows"], 0)

    def test_progress_complete_flag(self):
        self.assertFalse(self.store.is_day_complete("s", "web", "2026-10-01"))
        self.store.mark_day_complete("s", "web", "2026-10-01", 10)
        self.assertTrue(self.store.is_day_complete("s", "web", "2026-10-01"))

    def test_status_date_range(self):
        self.store.upsert_rows("s", "web", [
            api_row("2026-10-01", "q1", "p1", 5),
            api_row("2026-10-03", "q1", "p1", 7)])
        info = self.store.date_range("s")
        self.assertEqual(info["min_date"], "2026-10-01")
        self.assertEqual(info["max_date"], "2026-10-03")
        self.assertEqual(info["days"], 2)
        self.assertEqual(info["rows"], 2)


class TestFetchDays(StoreCase):
    def test_resume_skips_complete_days(self):
        self.store.mark_day_complete("s", "web", "2026-10-01", 4)
        client = FakeClient({
            "2026-10-01": [api_row("2026-10-01", "q1", "p1", 9)],
            "2026-10-02": [api_row("2026-10-02", "q1", "p1", 2)],
        })
        logs = []
        summary = commands.fetch_days(
            client, self.store, "s",
            [date(2026, 10, 1), date(2026, 10, 2)],
            today=date(2026, 10, 29), sleep_fn=lambda s: None,
            log=logs.append)
        self.assertEqual([c[1] for c in client.calls], ["2026-10-02"])
        self.assertEqual(summary["days_skipped"], 1)
        self.assertEqual(summary["days_done"], 1)

    def test_resume_refetches_incomplete_day(self):
        # Ada baris tersimpan tapi hari tidak ditandai complete
        # (mis. run sebelumnya kena batas harian) -> ditarik ulang.
        self.store.upsert_rows("s", "web",
                               [api_row("2026-10-01", "q1", "p1", 5)])
        client = FakeClient({
            "2026-10-01": [api_row("2026-10-01", "q1", "p1", 8)],
        })
        commands.fetch_days(client, self.store, "s", [date(2026, 10, 1)],
                            today=date(2026, 10, 29),
                            sleep_fn=lambda s: None, log=lambda m: None)
        self.assertEqual(len(client.calls), 1)
        agg = self.store.aggregate("s", "web", "2026-10-01", "2026-10-01")
        self.assertEqual(agg[("q1", "p1")]["clicks"], 8)

    def test_daily_limit_stops_and_leaves_day_incomplete(self):
        many = [api_row("2026-10-01", "q%d" % i, "p", 1) for i in range(250)]
        client = FakeClient({"2026-10-01": many,
                             "2026-10-02": [api_row("2026-10-02", "q", "p", 1)]})
        summary = commands.fetch_days(
            client, self.store, "s",
            [date(2026, 10, 1), date(2026, 10, 2)],
            today=date(2026, 10, 29), daily_limit=100,
            sleep_fn=lambda s: None, log=lambda m: None)
        self.assertTrue(summary["hit_limit"])
        self.assertEqual(summary["rows"], 100)
        self.assertFalse(self.store.is_day_complete("s", "web", "2026-10-01"))
        # Hari kedua tidak ikut ditarik karena sudah kena batas.
        self.assertEqual([c[1] for c in client.calls], ["2026-10-01"])

    def test_daily_limit_warning_logged(self):
        many = [api_row("2026-10-01", "q%d" % i, "p", 1) for i in range(950)]
        client = FakeClient({"2026-10-01": many})
        logs = []
        summary = commands.fetch_days(
            client, self.store, "s", [date(2026, 10, 1)],
            today=date(2026, 10, 29), daily_limit=1000, warn_at=900,
            sleep_fn=lambda s: None, log=logs.append)
        self.assertFalse(summary["hit_limit"])
        self.assertTrue(any("peringatan" in m for m in logs))
        self.assertTrue(self.store.is_day_complete("s", "web", "2026-10-01"))


class TestAnalysis(unittest.TestCase):
    def test_decay_math_and_order(self):
        recent = {("a", "p"): {"clicks": 10, "impressions": 100},
                  ("b", "p"): {"clicks": 40, "impressions": 400}}
        previous = {("a", "p"): {"clicks": 50, "impressions": 500},
                    ("b", "p"): {"clicks": 100, "impressions": 1000}}
        rows = analysis.decay_rows(recent, previous)
        self.assertEqual([r["query"] for r in rows], ["b", "a"])
        self.assertAlmostEqual(rows[0]["pct"], -60.0)
        self.assertAlmostEqual(rows[1]["pct"], -80.0)

    def test_decay_excludes_gainers_and_zero_previous(self):
        recent = {("naik", "p"): {"clicks": 50, "impressions": 1},
                  ("baru", "p"): {"clicks": 5, "impressions": 1}}
        previous = {("naik", "p"): {"clicks": 10, "impressions": 1}}
        rows = analysis.decay_rows(recent, previous)
        self.assertEqual(rows, [])

    def test_compare_periods_pct_none_on_zero_previous(self):
        rows = analysis.compare_periods(
            {("x", "p"): {"clicks": 7, "impressions": 1}}, {})
        self.assertIsNone(rows[0]["pct"])
        self.assertEqual(rows[0]["click_diff"], 7)

    def test_subtract_months(self):
        self.assertEqual(analysis.subtract_months(date(2026, 11, 1), 16),
                         date(2025, 7, 1))
        # 31 Mar minus 1 bulan dijepit ke 28 Feb (2026 bukan kabisat).
        self.assertEqual(analysis.subtract_months(date(2026, 3, 31), 1),
                         date(2026, 2, 28))

    def test_totals(self):
        agg = {("a", "p"): {"clicks": 3, "impressions": 30},
               ("b", "p"): {"clicks": 4, "impressions": 40}}
        self.assertEqual(analysis.totals(agg),
                         {"clicks": 7, "impressions": 70})


class TestCommands(StoreCase):
    def _seed(self, day, query, clicks):
        self.store.upsert_rows("s", "web", [api_row(day, query, "p", clicks)])
        self.store.mark_day_complete("s", "web", day, 1)

    def test_snapshot_end_is_today_minus_3(self):
        self._seed("2026-10-20", "q", 5)
        client = FakeClient({"2026-10-21": [api_row("2026-10-21", "q", "p", 6)],
                             "2026-10-26": [api_row("2026-10-26", "q", "p", 1)]})
        summary = commands.cmd_snapshot(
            client, self.store, "s", today=date(2026, 10, 29),
            sleep_fn=lambda s: None, log=lambda m: None)
        self.assertEqual(summary["end"], "2026-10-26")
        self.assertEqual(summary["start"], "2026-10-21")
        self.assertIn(("s", "2026-10-26"), client.calls)

    def test_snapshot_empty_db_starts_30_days_back(self):
        client = FakeClient({})
        summary = commands.cmd_snapshot(
            client, self.store, "s", today=date(2026, 10, 29),
            sleep_fn=lambda s: None, log=lambda m: None)
        self.assertEqual(summary["start"], "2026-09-27")
        self.assertEqual(summary["end"], "2026-10-26")

    def test_yoy_totals_and_missing_previous(self):
        for i in range(2, 7):
            self._seed("2026-10-2%d" % i, "q", 10)
        res = commands.cmd_yoy(self.store, "s", days=5,
                               today=date(2026, 10, 29))
        self.assertEqual(res["recent_totals"]["clicks"], 50)
        self.assertFalse(res["has_previous_data"])
        self.assertEqual(res["previous_totals"]["clicks"], 0)
        self.assertEqual(res["previous"][0], "2025-10-22")

    def test_yoy_with_previous_data(self):
        for i in range(2, 7):
            self._seed("2026-10-2%d" % i, "q", 10)
            self._seed("2025-10-2%d" % i, "q", 20)
        res = commands.cmd_yoy(self.store, "s", days=5,
                               today=date(2026, 10, 29))
        self.assertTrue(res["has_previous_data"])
        self.assertEqual(res["recent_totals"]["clicks"], 50)
        self.assertEqual(res["previous_totals"]["clicks"], 100)

    def test_decay_command_periods(self):
        for day in range(1, 31):
            self._seed("2026-09-%02d" % day, "turun", 20)
            self._seed("2026-10-%02d" % min(day, 26), "turun", 5)
        res = commands.cmd_decay(self.store, "s", days=30,
                                 today=date(2026, 10, 29))
        self.assertEqual(res["recent"][1], "2026-10-26")
        self.assertEqual(len(res["rows"]), 1)
        self.assertEqual(res["rows"][0]["query"], "turun")


class TestCliParsing(unittest.TestCase):
    def test_backfill_defaults(self):
        args = build_parser().parse_args(
            ["backfill", "--site", "https://example.com/"])
        self.assertEqual(args.months, 16)
        self.assertEqual(args.search_type, "web")

    def test_decay_days_flag(self):
        args = build_parser().parse_args(
            ["decay", "--site", "s", "--days", "7"])
        self.assertEqual(args.days, 7)

    def test_all_subcommands_parse(self):
        parser = build_parser()
        for argv in (["auth"], ["sites"],
                     ["backfill", "--site", "s"],
                     ["snapshot", "--site", "s"],
                     ["decay", "--site", "s"],
                     ["yoy", "--site", "s"],
                     ["status"], ["status", "--site", "s"]):
            args = parser.parse_args(argv)
            self.assertTrue(args.command)


class TestAuth(unittest.TestCase):
    def test_token_file_chmod_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "token.json")
            auth.save_token(path, {"access_token": "x"})
            mode = stat.S_IMODE(os.stat(path).st_mode)
            self.assertEqual(mode, 0o600)

    def test_refresh_on_expiry_keeps_old_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "token.json")
            auth.save_token(path, {
                "access_token": "old",
                "refresh_token": "keep-me",
                "expires_at": int(time.time()) - 100,
            })
            seen = {}

            def fn(url, fields):
                seen.update(fields)
                return {"access_token": "new",
                        "expires_in": 3600}  # tanpa refresh_token baru

            token = auth.get_access_token("cid", "csec", path, fn)
            self.assertEqual(token, "new")
            self.assertEqual(seen["grant_type"], "refresh_token")
            saved = auth.load_token(path)
            self.assertEqual(saved["refresh_token"], "keep-me")
            self.assertEqual(saved["access_token"], "new")

    def test_valid_token_not_refreshed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "token.json")
            auth.save_token(path, {
                "access_token": "valid",
                "refresh_token": "r",
                "expires_at": int(time.time()) + 3600,
            })

            def fn(url, fields):
                raise AssertionError("tidak boleh refresh")

            self.assertEqual(auth.get_access_token("cid", "csec", path, fn),
                             "valid")

    def test_missing_token_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nope.json")
            with self.assertRaises(RuntimeError):
                auth.get_access_token("cid", "csec", path, lambda u, f: {})

    def test_auth_url_scope_readonly_only(self):
        url = auth.build_auth_url("cid", "http://127.0.0.1:9/")
        self.assertIn("webmasters.readonly", url)
        self.assertNotIn("webmasters ", url.replace("webmasters.readonly", ""))


if __name__ == "__main__":
    unittest.main()
