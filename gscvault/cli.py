"""Antarmuka baris perintah gscvault."""

import argparse
import os
import sys
import urllib.error

from . import auth, commands
from .api import GscClient
from .store import Store, default_db_path


def _fmt_num(value):
    if value == int(value):
        return "%d" % int(value)
    return "%.2f" % value


def _fmt_pct(pct):
    if pct is None:
        return "n/a (baru)"
    sign = "+" if pct >= 0 else ""
    return "%s%.1f%%" % (sign, pct)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="gscvault",
        description="Arsipir lokal-first Google Search Console "
                    "(backfill, snapshot, decay, YoY) ke SQLite.")
    parser.add_argument("--db", default=None,
                        help="path file SQLite (default ~/.config/gscvault/gscvault.db)")
    parser.add_argument("--token-file", default=None,
                        help="path token.json (default ~/.config/gscvault/token.json)")
    parser.add_argument("--client-id", default=None,
                        help="OAuth client id (atau env GSCVAULT_CLIENT_ID)")
    parser.add_argument("--client-secret", default=None,
                        help="OAuth client secret (atau env GSCVAULT_CLIENT_SECRET)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("auth", help="login OAuth read-only dan simpan token")
    sub.add_parser("sites", help="daftar properti Search Console")

    p = sub.add_parser("backfill", help="tarik histori per hari (resume)")
    p.add_argument("--site", required=True)
    p.add_argument("--months", type=int, default=16)
    p.add_argument("--search-type", default="web")

    p = sub.add_parser("snapshot", help="tarik inkremental hari terbaru")
    p.add_argument("--site", required=True)
    p.add_argument("--search-type", default="web")

    p = sub.add_parser("decay", help="klik menurun vs periode sebelumnya")
    p.add_argument("--site", required=True)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--search-type", default="web")

    p = sub.add_parser("yoy", help="tahun ini vs tahun lalu")
    p.add_argument("--site", required=True)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--search-type", default="web")

    p = sub.add_parser("status", help="cakupan data tersimpan")
    p.add_argument("--site", default=None)
    p.add_argument("--search-type", default="web")
    return parser


def _client_and_store(args):
    client_id = args.client_id or os.environ.get("GSCVAULT_CLIENT_ID")
    client_secret = args.client_secret or os.environ.get("GSCVAULT_CLIENT_SECRET")
    if not client_id or not client_secret:
        print("error: butuh --client-id/--client-secret atau env "
              "GSCVAULT_CLIENT_ID/GSCVAULT_CLIENT_SECRET", file=sys.stderr)
        return None, None, 2
    token_file = args.token_file or auth.default_token_path()
    try:
        access = auth.get_access_token(client_id, client_secret, token_file)
    except RuntimeError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return None, None, 2
    store = Store(args.db or default_db_path())
    return GscClient(access), store, 0


def entry(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "auth":
            client_id = args.client_id or os.environ.get("GSCVAULT_CLIENT_ID")
            client_secret = (args.client_secret
                             or os.environ.get("GSCVAULT_CLIENT_SECRET"))
            if not client_id or not client_secret:
                print("error: butuh --client-id/--client-secret atau env "
                      "GSCVAULT_CLIENT_ID/GSCVAULT_CLIENT_SECRET",
                      file=sys.stderr)
                return 2
            token_file = args.token_file or auth.default_token_path()
            auth.run_auth_flow(client_id, client_secret, token_file)
            print("token tersimpan di %s" % token_file)
            return 0

        client, store, code = _client_and_store(args)
        if client is None:
            return code
        try:
            if args.command == "sites":
                for site in client.list_sites():
                    print(site)
                return 0
            if args.command == "backfill":
                s = commands.cmd_backfill(
                    client, store, args.site, months=args.months,
                    search_type=args.search_type)
                print("backfill %s: %s s.d. %s — %d hari baru, "
                      "%d hari dilewati (sudah tersimpan), %d baris"
                      % (s["site"], s["start"], s["end"], s["days_done"],
                         s["days_skipped"], s["rows"]))
                if s["hit_limit"]:
                    print("berhenti karena batas harian API; "
                          "jalankan lagi besok untuk melanjutkan")
                return 0
            if args.command == "snapshot":
                s = commands.cmd_snapshot(
                    client, store, args.site, search_type=args.search_type)
                print("snapshot %s: %s s.d. %s — %d hari baru, "
                      "%d hari dilewati, %d baris"
                      % (s["site"], s["start"], s["end"], s["days_done"],
                         s["days_skipped"], s["rows"]))
                return 0
            if args.command == "decay":
                res = commands.cmd_decay(store, args.site, days=args.days,
                                         search_type=args.search_type)
                print("decay %s: %s s.d. %s vs %s s.d. %s"
                      % (res["site"], res["recent"][0], res["recent"][1],
                         res["previous"][0], res["previous"][1]))
                print("%-40s %10s %10s %10s" %
                      ("query / page", "dulu", "kini", "perubahan"))
                for row in res["rows"][:50]:
                    print("%-40s %10s %10s %10s" % (
                        (row["query"] + " | " + row["page"])[:40],
                        _fmt_num(row["previous_clicks"]),
                        _fmt_num(row["recent_clicks"]),
                        _fmt_pct(row["pct"])))
                if not res["rows"]:
                    print("tidak ada penurunan klik pada periode ini")
                return 0
            if args.command == "yoy":
                res = commands.cmd_yoy(store, args.site, days=args.days,
                                       search_type=args.search_type)
                print("yoy %s: %s s.d. %s vs %s s.d. %s"
                      % (res["site"], res["recent"][0], res["recent"][1],
                         res["previous"][0], res["previous"][1]))
                rt, pt = res["recent_totals"], res["previous_totals"]
                print("total klik: %s (dulu %s, %s)"
                      % (_fmt_num(rt["clicks"]), _fmt_num(pt["clicks"]),
                         _fmt_pct((rt["clicks"] - pt["clicks"]) / pt["clicks"] * 100
                                  if pt["clicks"] else None)))
                print("total impresi: %s (dulu %s)"
                      % (_fmt_num(rt["impressions"]),
                         _fmt_num(pt["impressions"])))
                if not res["has_previous_data"]:
                    print("catatan: tidak ada data tahun lalu pada rentang "
                          "ini (retensi API 16 bulan; backfill belum "
                          "menjangkau)")
                return 0
            if args.command == "status":
                rows = commands.cmd_status(store, args.site,
                                           search_type=args.search_type)
                if not rows:
                    print("belum ada data tersimpan")
                    return 0
                for info in rows:
                    print("%s: %s s.d. %s, %d hari, %d baris"
                          % (info["site"], info["min_date"],
                             info["max_date"], info["days"], info["rows"]))
                return 0
        finally:
            store.close()
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            body = ""
        print("error API HTTP %s: %s" % (exc.code, body), file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print("error jaringan: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(entry())
