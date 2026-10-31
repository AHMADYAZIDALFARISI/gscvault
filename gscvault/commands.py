"""Logika perintah gscvault: backfill, snapshot, decay, yoy, status."""

import time
from datetime import date, timedelta

from . import analysis
from .api import ROW_LIMIT

DAILY_ROW_LIMIT = 50000
DAILY_ROW_WARN_AT = 45000
DATA_LATENCY_DAYS = 3


def _fetch_one_day(client, store, site, day, search_type, today_str,
                   daily_limit, warn_at, sleep_fn, log):
    """Tarik satu tanggal sampai habis (paginasi). Mengembalikan
    (rows, hit_limit). Rows sudah disimpan + progress ditandai complete
    bila tidak kena batas harian."""
    used = store.get_api_usage(site, today_str)
    if used >= daily_limit:
        return 0, True
    day_rows, _pages = client.query_all_pages(
        site, day, search_type, ROW_LIMIT)
    # query_all_pages tidak tahu batas harian; potong di sini bila perlu.
    # Praktiknya satu hari jarang melebihi sisa kuota; bila melebihi,
    # simpan sebagian dan JANGAN tandai complete supaya bisa dilanjutkan.
    remaining = daily_limit - used
    truncated = False
    if len(day_rows) > remaining:
        day_rows = day_rows[:remaining]
        truncated = True
    store.upsert_rows(site, search_type, day_rows)
    store.add_api_usage(site, today_str, len(day_rows))
    used_after = used + len(day_rows)
    if used_after >= warn_at and used_after < daily_limit:
        log("peringatan: pemakaian API hari ini %d/%d baris (situs %s)"
            % (used_after, daily_limit, site))
    if truncated or used_after >= daily_limit:
        return len(day_rows), True
    store.mark_day_complete(site, search_type, day, len(day_rows))
    sleep_fn(0.1)
    return len(day_rows), False


def fetch_days(client, store, site, days, search_type="web", today=None,
               daily_limit=DAILY_ROW_LIMIT, warn_at=DAILY_ROW_WARN_AT,
               sleep_fn=None, log=None):
    """Tarik daftar tanggal (list date). Melewati hari yang sudah
    complete (resume). Mengembalikan ringkasan dict."""
    if today is None:
        today = date.today()
    if sleep_fn is None:
        sleep_fn = time.sleep
    if log is None:
        log = print
    today_str = today.isoformat()
    done, skipped, rows_total = 0, 0, 0
    hit_limit = False
    for day in days:
        day_str = day.isoformat()
        if store.is_day_complete(site, search_type, day_str):
            skipped += 1
            continue
        rows, hit_limit = _fetch_one_day(
            client, store, site, day_str, search_type, today_str,
            daily_limit, warn_at, sleep_fn, log)
        rows_total += rows
        if hit_limit:
            log("batas harian API tercapai (%d baris/situs); "
                "lanjutkan besok — progres per hari sudah tersimpan"
                % daily_limit)
            break
        done += 1
    return {"days_done": done, "days_skipped": skipped,
            "rows": rows_total, "hit_limit": hit_limit}


def cmd_backfill(client, store, site, months=16, search_type="web",
                 today=None, **kw):
    """Backfill dari (today minus N bulan) sampai (today - 3 hari)."""
    if today is None:
        today = date.today()
    start = analysis.subtract_months(today, months)
    end = today - timedelta(days=DATA_LATENCY_DAYS)
    days = list(analysis.daterange(start, end))
    summary = fetch_days(client, store, site, days, search_type,
                         today=today, **kw)
    summary.update({"site": site, "start": start.isoformat(),
                    "end": end.isoformat()})
    return summary


def cmd_snapshot(client, store, site, search_type="web", today=None, **kw):
    """Tarik inkremental hari-hari terbaru yang belum tersimpan.
    Bila belum ada data sama sekali, mulai dari 30 hari ke belakang."""
    if today is None:
        today = date.today()
    end = today - timedelta(days=DATA_LATENCY_DAYS)
    latest = store.latest_date(site, search_type)
    if latest:
        y, m, d = (int(x) for x in latest.split("-"))
        start = date(y, m, d) + timedelta(days=1)
    else:
        start = end - timedelta(days=29)
    if start > end:
        return {"site": site, "start": start.isoformat(),
                "end": end.isoformat(), "days_done": 0,
                "days_skipped": 0, "rows": 0, "hit_limit": False}
    days = list(analysis.daterange(start, end))
    summary = fetch_days(client, store, site, days, search_type,
                         today=today, **kw)
    summary.update({"site": site, "start": start.isoformat(),
                    "end": end.isoformat()})
    return summary


def _periods(end, days):
    recent_start = end - timedelta(days=days - 1)
    prev_end = recent_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return (recent_start, end, prev_start, prev_end)


def cmd_decay(store, site, days=30, search_type="web", today=None):
    """Perbandingan N hari terakhir vs N hari sebelumnya."""
    if today is None:
        today = date.today()
    end = today - timedelta(days=DATA_LATENCY_DAYS)
    rs, re_, ps, pe = _periods(end, days)
    recent = store.aggregate(site, search_type, rs.isoformat(), re_.isoformat())
    previous = store.aggregate(site, search_type, ps.isoformat(), pe.isoformat())
    rows = analysis.decay_rows(recent, previous)
    return {
        "site": site,
        "recent": (rs.isoformat(), re_.isoformat()),
        "previous": (ps.isoformat(), pe.isoformat()),
        "rows": rows,
    }


def cmd_yoy(store, site, days=30, search_type="web", today=None):
    """Perbandingan rentang tahun ini vs rentang yang sama tahun lalu."""
    if today is None:
        today = date.today()
    end = today - timedelta(days=DATA_LATENCY_DAYS)
    recent_start = end - timedelta(days=days - 1)
    prior_end = end - timedelta(days=365)
    prior_start = recent_start - timedelta(days=365)
    recent = store.aggregate(site, search_type,
                             recent_start.isoformat(), end.isoformat())
    previous = store.aggregate(site, search_type,
                               prior_start.isoformat(), prior_end.isoformat())
    rows = analysis.compare_periods(recent, previous)
    return {
        "site": site,
        "recent": (recent_start.isoformat(), end.isoformat()),
        "previous": (prior_start.isoformat(), prior_end.isoformat()),
        "recent_totals": analysis.totals(recent),
        "previous_totals": analysis.totals(previous),
        "rows": rows,
        "has_previous_data": bool(previous),
    }


def cmd_status(store, site=None, search_type="web"):
    """Cakupan data per situs."""
    sites = [site] if site else store.sites_in_db()
    out = []
    for s in sites:
        info = store.date_range(s, search_type)
        info["site"] = s
        out.append(info)
    return out
