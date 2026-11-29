# gsc-vault (`gscvault`)

A **local-first, zero-dependency Python CLI** for archiving Google Search Console performance data into a local SQLite database — with built-in resumable 16-month backfill, incremental daily snapshots, click-decay analysis, and year-over-year (YoY) comparison.

## Problem Statement

Google Search Console retains only a **rolling 16-month window** of search performance history with no recovery once older days roll off. The web UI caps exports at 1,000 rows, and the official BigQuery bulk export only records data moving forward from activation (no historical backfill).

`gscvault` pulls available historical data directly from the Search Console API (read-only OAuth) into a local SQLite database you own and can query freely.

## Key Features

- **Stdlib-only Python (`>= 3.10`):** Zero third-party runtime dependencies.
- **Resumable 16-month backfill:** Pulls daily query/page rows and automatically skips already-archived dates if interrupted.
- **Incremental snapshots:** `gscvault snapshot` fetches only new days (ideal for daily cron jobs), respecting Google's 2–3 day data latency.
- **Built-in analytics queries:** `decay` (recent window vs. preceding period) and `yoy` (current window vs. same period last year).
- **Quota-aware:** Paginates at 25,000 rows/request and stops cleanly at Google's 50,000 rows/day/site/search-type limit.
- **Local-first & secure:** Read-only OAuth scope; token saved to `~/.config/gscvault/token.json` with `chmod 600` and automatic refresh.

## Installation

Requires **Python 3.10+** (standard library only).

```bash
git clone https://github.com/AHMADYAZIDALFARISI/gscvault.git
cd gscvault
pip install .
```

You can also run it directly from the repository root without installing:

```bash
python -m gscvault --help
```

## One-Time OAuth Setup

No OAuth credentials are bundled in this repository. Create your own Desktop OAuth client in Google Cloud Console:

1. Create or select a project in Google Cloud Console.
2. Enable **Google Search Console API** under *APIs & Services → Library*.
3. Create an **OAuth Client ID** of type **Desktop app** under *APIs & Services → Credentials*.
4. Authenticate locally (read-only scope):

```bash
export GSCVAULT_CLIENT_ID="your-client-id"
export GSCVAULT_CLIENT_SECRET="your-client-secret"
gscvault auth
```

Credentials can also be passed via `--client-id` and `--client-secret`. You can only query Search Console properties verified under your own Google account.

## Usage

```bash
# List verified Search Console properties
gscvault sites

# Backfill up to 16 months of daily history (resumable; stops at T-3 days)
gscvault backfill --site https://example.com/
gscvault backfill --site sc-domain:example.com --months 6

# Incremental fetch for newly available days (cron-friendly)
gscvault snapshot --site https://example.com/

# Inspect archived date ranges and row counts
gscvault status
gscvault status --site https://example.com/

# Find queries/pages losing clicks (last 30 days vs. prior 30 days)
gscvault decay --site https://example.com/ --days 30

# Year-over-year comparison
gscvault yoy --site https://example.com/ --days 30
```

### Global Options & Storage

- `--db <PATH>`: Custom SQLite database path (default: `~/.config/gscvault/gscvault.db`).
- `--token-file <PATH>`: Custom OAuth token path (default: `~/.config/gscvault/token.json`).
- `--search-type <TYPE>`: Search type filter (default: `web`).
- **SQLite table `rows`:** `site, search_type, date, query, page, clicks, impressions, ctr, position` — queryable directly with `sqlite3`.
- **Exit codes:** `0` success · `1` API/network error · `2` missing arguments, credentials, or token.

## Testing

```bash
python -m unittest discover -s tests -v
```

## Known Limitations

- **Large sites take multiple days to backfill:** Google enforces a 50,000 rows/day/site/search-type API quota. Re-run `backfill` across days until all dates are archived.
- **Anonymized queries are omitted by Google:** Low-volume anonymized queries do not appear as individual rows even though site totals include them.
- **2–3 day reporting latency:** Both `backfill` and `snapshot` stop 3 days before today to avoid incomplete figures.
- **16-month ceiling:** The API cannot retrieve data older than Google's 16-month rolling window.
- **Manual OAuth setup:** Requires creating your own Google Cloud Desktop OAuth client.

## License

MIT — see [`LICENSE`](./LICENSE).

---

### Ringkasan (Bahasa Indonesia)

`gscvault` adalah CLI Python lokal-first (tanpa dependensi eksternal) untuk mengarsipkan data performa Google Search Console (klik, impresi, CTR, posisi per query & halaman) ke SQLite sebelum terhapus oleh batas retensi bergulir 16 bulan, lengkap dengan backfill bertahap, snapshot harian, serta analisis penurunan (`decay`) dan perbandingan tahunan (`yoy`).
