"""Penyimpanan SQLite untuk data Search Console.

Skema:
- rows: satu baris per (site, search_type, date, query, page).
  INSERT OR REPLACE = dedupe otomatis.
- progress: progres backfill per (site, search_type, date); dipakai
  resume — hari yang sudah complete dilewati pada run berikutnya.
- api_usage: jumlah baris API yang ditarik per (site, tanggal tarik);
  dipakai menegakkan batas 50.000 baris/hari/situs.
"""

import os
import sqlite3

DEFAULT_DB_PATH = os.path.expanduser("~/.config/gscvault/gscvault.db")


def default_db_path():
    return os.environ.get("GSCVAULT_DB", DEFAULT_DB_PATH)


class Store:
    def __init__(self, db_path=None):
        self.db_path = db_path or default_db_path()
        directory = os.path.dirname(self.db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS rows (
                site TEXT NOT NULL,
                search_type TEXT NOT NULL,
                date TEXT NOT NULL,
                query TEXT NOT NULL,
                page TEXT NOT NULL,
                clicks REAL NOT NULL DEFAULT 0,
                impressions REAL NOT NULL DEFAULT 0,
                ctr REAL NOT NULL DEFAULT 0,
                position REAL NOT NULL DEFAULT 0,
                PRIMARY KEY (site, search_type, date, query, page)
            );
            CREATE TABLE IF NOT EXISTS progress (
                site TEXT NOT NULL,
                search_type TEXT NOT NULL,
                date TEXT NOT NULL,
                rows_fetched INTEGER NOT NULL DEFAULT 0,
                complete INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (site, search_type, date)
            );
            CREATE TABLE IF NOT EXISTS api_usage (
                site TEXT NOT NULL,
                fetch_date TEXT NOT NULL,
                rows_fetched INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (site, fetch_date)
            );
        """)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def upsert_rows(self, site, search_type, api_rows):
        """Simpan baris mentah API. api_rows: list dict dengan keys
        clicks, impressions, ctr, position, dan keys = [date, query, page].
        Mengembalikan jumlah baris ditulis."""
        data = []
        for row in api_rows:
            keys = row.get("keys", [])
            if len(keys) != 3:
                continue
            date, query, page = keys
            data.append((
                site, search_type, date, query, page,
                float(row.get("clicks", 0)),
                float(row.get("impressions", 0)),
                float(row.get("ctr", 0)),
                float(row.get("position", 0)),
            ))
        if data:
            self.conn.executemany(
                "INSERT OR REPLACE INTO rows "
                "(site, search_type, date, query, page, clicks, impressions, "
                "ctr, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", data)
            self.conn.commit()
        return len(data)

    def mark_day_complete(self, site, search_type, date, rows_fetched):
        self.conn.execute(
            "INSERT INTO progress (site, search_type, date, rows_fetched, "
            "complete, updated_at) VALUES (?, ?, ?, ?, 1, "
            "datetime('now')) ON CONFLICT(site, search_type, date) DO UPDATE "
            "SET rows_fetched=excluded.rows_fetched, complete=1, "
            "updated_at=datetime('now')",
            (site, search_type, date, rows_fetched))
        self.conn.commit()

    def is_day_complete(self, site, search_type, date):
        cur = self.conn.execute(
            "SELECT complete FROM progress WHERE site=? AND search_type=? "
            "AND date=?", (site, search_type, date))
        row = cur.fetchone()
        return bool(row and row[0] == 1)

    def get_api_usage(self, site, fetch_date):
        cur = self.conn.execute(
            "SELECT rows_fetched FROM api_usage WHERE site=? AND fetch_date=?",
            (site, fetch_date))
        row = cur.fetchone()
        return int(row[0]) if row else 0

    def add_api_usage(self, site, fetch_date, rows):
        self.conn.execute(
            "INSERT INTO api_usage (site, fetch_date, rows_fetched) "
            "VALUES (?, ?, ?) ON CONFLICT(site, fetch_date) DO UPDATE SET "
            "rows_fetched = rows_fetched + excluded.rows_fetched",
            (site, fetch_date, rows))
        self.conn.commit()

    def sites_in_db(self):
        cur = self.conn.execute("SELECT DISTINCT site FROM rows ORDER BY site")
        return [r[0] for r in cur.fetchall()]

    def date_range(self, site, search_type="web"):
        cur = self.conn.execute(
            "SELECT MIN(date), MAX(date), COUNT(DISTINCT date), COUNT(*) "
            "FROM rows WHERE site=? AND search_type=?",
            (site, search_type))
        row = cur.fetchone()
        return {
            "min_date": row[0], "max_date": row[1],
            "days": int(row[2] or 0), "rows": int(row[3] or 0),
        }

    def latest_date(self, site, search_type="web"):
        cur = self.conn.execute(
            "SELECT MAX(date) FROM rows WHERE site=? AND search_type=?",
            (site, search_type))
        row = cur.fetchone()
        return row[0] if row else None

    def aggregate(self, site, search_type, start, end):
        """Total clicks/impressions per (query, page) pada rentang tanggal.
        Mengembalikan dict {(query, page): {'clicks': x, 'impressions': y}}."""
        cur = self.conn.execute(
            "SELECT query, page, SUM(clicks), SUM(impressions) FROM rows "
            "WHERE site=? AND search_type=? AND date>=? AND date<=? "
            "GROUP BY query, page", (site, search_type, start, end))
        out = {}
        for query, page, clicks, impressions in cur.fetchall():
            out[(query, page)] = {
                "clicks": float(clicks or 0),
                "impressions": float(impressions or 0),
            }
        return out
