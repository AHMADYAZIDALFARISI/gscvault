"""Klien Google Search Console API (Search Analytics + Sites).

Hanya memakai urllib. Fungsi request bisa di-inject untuk pengujian
tanpa jaringan: request_fn(method, url, body_dict) -> dict.
"""

import json
import urllib.parse
import urllib.request

API_BASE = "https://www.googleapis.com/webmasters/v3"
ROW_LIMIT = 25000


def encode_site(site):
    """Encode site URL untuk path API. Contoh: 'sc-domain:example.com'
    menjadi 'sc-domain%3Aexample.com'."""
    return urllib.parse.quote(site, safe="")


def _default_request(method, url, body, access_token):
    data = None
    headers = {"Authorization": "Bearer " + access_token}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = resp.read()
    if not raw:
        return {}
    return json.loads(raw)


class GscClient:
    def __init__(self, access_token, request_fn=None):
        self.access_token = access_token
        self.request_fn = request_fn

    def _request(self, method, url, body=None):
        if self.request_fn is not None:
            return self.request_fn(method, url, body)
        return _default_request(method, url, body, self.access_token)

    def list_sites(self):
        data = self._request("GET", API_BASE + "/sites", None)
        entries = data.get("siteEntry", []) or []
        return [e["siteUrl"] for e in entries if "siteUrl" in e]

    def query_day(self, site, day, search_type="web", row_limit=ROW_LIMIT,
                  start_row=0):
        """Satu request searchAnalytics untuk satu tanggal. day = 'YYYY-MM-DD'.
        Mengembalikan list baris mentah API."""
        url = API_BASE + "/sites/%s/searchAnalytics/query" % encode_site(site)
        body = {
            "startDate": day,
            "endDate": day,
            "dimensions": ["date", "query", "page"],
            "rowLimit": row_limit,
            "startRow": start_row,
        }
        if search_type:
            body["searchType"] = search_type
        data = self._request("POST", url, body)
        return data.get("rows", []) or []

    def query_all_pages(self, site, day, search_type="web",
                        row_limit=ROW_LIMIT):
        """Semua halaman untuk satu tanggal via paginasi startRow.
        Mengembalikan (rows, pages). Berhenti saat satu halaman
        mengembalikan kurang dari row_limit."""
        rows = []
        start_row = 0
        pages = 0
        while True:
            page = self.query_day(site, day, search_type, row_limit, start_row)
            pages += 1
            rows.extend(page)
            if len(page) < row_limit:
                break
            start_row += len(page)
        return rows, pages
