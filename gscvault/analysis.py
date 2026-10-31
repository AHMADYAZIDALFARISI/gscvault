"""Fungsi murni: tanggal, perbandingan periode, decay, YoY.

Sengaja tanpa I/O supaya mudah diuji dan mudah dipahami.
"""

from datetime import date, timedelta


def subtract_months(d, months):
    """Kurangi sejumlah bulan kalender. Contoh: 2026-11-01 minus 16 bulan
    = 2025-07-01. Tanggal dijepit ke akhir bulan bila perlu
    (31 Mar minus 1 bulan = 28/29 Feb)."""
    month_index = d.year * 12 + (d.month - 1) - months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    day = d.day
    while True:
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1


def daterange(start, end):
    """Yield tanggal dari start sampai end inklusif."""
    cur = start
    while cur <= end:
        yield cur
        cur += timedelta(days=1)


def shift_days(d, days):
    return d + timedelta(days=days)


def _pct_change(recent, previous):
    if previous == 0:
        return None
    return (recent - previous) / previous * 100.0


def compare_periods(recent, previous):
    """Bandingkan dua agregat {(query, page): {'clicks', 'impressions'}}.
    Mengembalikan list dict terurut berdasarkan selisih klik absolut
    terbesar, masing-masing dengan pct (None bila previous = 0)."""
    keys = set(recent) | set(previous)
    out = []
    for key in keys:
        r = recent.get(key, {"clicks": 0, "impressions": 0})
        p = previous.get(key, {"clicks": 0, "impressions": 0})
        out.append({
            "query": key[0],
            "page": key[1],
            "recent_clicks": r["clicks"],
            "previous_clicks": p["clicks"],
            "click_diff": r["clicks"] - p["clicks"],
            "pct": _pct_change(r["clicks"], p["clicks"]),
            "recent_impressions": r["impressions"],
            "previous_impressions": p["impressions"],
        })
    out.sort(key=lambda r: abs(r["click_diff"]), reverse=True)
    return out


def decay_rows(recent, previous):
    """Subset compare_periods: hanya yang menurun (recent < previous),
    terurut berdasarkan jumlah klik yang hilang terbesar."""
    rows = [r for r in compare_periods(recent, previous)
            if r["recent_clicks"] < r["previous_clicks"]]
    rows.sort(key=lambda r: r["previous_clicks"] - r["recent_clicks"],
              reverse=True)
    return rows


def totals(agg):
    """Total clicks/impressions dari satu agregat."""
    clicks = sum(v["clicks"] for v in agg.values())
    impressions = sum(v["impressions"] for v in agg.values())
    return {"clicks": clicks, "impressions": impressions}
