"""OAuth 2.0 desktop flow untuk Google Search Console (read-only).

Client id/secret TIDAK PERNAH dibaked ke repo: dibaca dari environment
GSCVAULT_CLIENT_ID / GSCVAULT_CLIENT_SECRET atau flag CLI. Token
disimpan di ~/.config/gscvault/token.json dengan chmod 600.
"""

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"

DEFAULT_TOKEN_PATH = os.path.expanduser("~/.config/gscvault/token.json")


def default_token_path():
    return os.environ.get("GSCVAULT_TOKEN_FILE", DEFAULT_TOKEN_PATH)


def load_token(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def save_token(path, data):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _post_form(url, fields, request_fn=None):
    if request_fn is not None:
        return request_fn(url, fields)
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def exchange_code(client_id, client_secret, code, redirect_uri, request_fn=None):
    """Tukar authorization code menjadi token. Mengembalikan dict token."""
    fields = {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    data = _post_form(TOKEN_URL, fields, request_fn)
    now = int(time.time())
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "expires_at": now + int(data.get("expires_in", 3600)) - 60,
        "token_type": data.get("token_type", "Bearer"),
    }


def refresh_access_token(client_id, client_secret, token, request_fn=None):
    """Refresh access token. Mempertahankan refresh_token lama bila respons
    tidak membawa yang baru. Mengembalikan dict token baru."""
    fields = {
        "grant_type": "refresh_token",
        "refresh_token": token["refresh_token"],
        "client_id": client_id,
        "client_secret": client_secret,
    }
    data = _post_form(TOKEN_URL, fields, request_fn)
    now = int(time.time())
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or token.get("refresh_token"),
        "expires_at": now + int(data.get("expires_in", 3600)) - 60,
        "token_type": data.get("token_type", "Bearer"),
    }


def is_expired(token, now=None):
    if not token or not token.get("access_token"):
        return True
    if now is None:
        now = int(time.time())
    return now >= int(token.get("expires_at", 0))


def get_access_token(client_id, client_secret, token_path=None, request_fn=None):
    """Kembalikan access token yang masih berlaku, refresh bila perlu.
    Melempar RuntimeError bila belum ada token (jalankan `auth` dulu)."""
    path = token_path or default_token_path()
    token = load_token(path)
    if token is None:
        raise RuntimeError(
            "belum ada token tersimpan; jalankan `gscvault auth` dulu "
            "(butuh GSCVAULT_CLIENT_ID dan GSCVAULT_CLIENT_SECRET)"
        )
    if is_expired(token):
        if not token.get("refresh_token"):
            raise RuntimeError(
                "token kedaluwarsa dan tidak ada refresh token; "
                "jalankan `gscvault auth` ulang"
            )
        token = refresh_access_token(client_id, client_secret, token, request_fn)
        save_token(path, token)
    return token["access_token"]


def build_auth_url(client_id, redirect_uri):
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
    return AUTH_URL + "?" + urllib.parse.urlencode(params)


def run_auth_flow(client_id, client_secret, token_path=None, timeout=300,
                  print_fn=print):
    """Jalankan OAuth desktop flow: cetak URL, tangkap code lewat
    redirect localhost, tukar menjadi token, simpan. Mengembalikan token."""
    path = token_path or default_token_path()
    holder = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - nama dari http.server
            query = urllib.parse.urlparse(self.path).query
            params = urllib.parse.parse_qs(query)
            if "code" in params:
                holder["code"] = params["code"][0]
                body = b"Login berhasil. Jendela ini boleh ditutup."
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                body = b"Login gagal: tidak ada code."
                self.send_response(400)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *args):  # senyap
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    redirect_uri = "http://127.0.0.1:%d/" % port
    url = build_auth_url(client_id, redirect_uri)
    print_fn("Buka URL ini di browser dan izinkan akses read-only:")
    print_fn(url)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    deadline = time.time() + timeout
    while "code" not in holder and time.time() < deadline:
        time.sleep(0.5)
    server.shutdown()
    if "code" not in holder:
        raise RuntimeError("waktu tunggu login habis (timeout %d detik)" % timeout)
    token = exchange_code(client_id, client_secret, holder["code"], redirect_uri)
    if not token.get("refresh_token"):
        raise RuntimeError(
            "Google tidak mengembalikan refresh token; hapus izin aplikasi "
            "di akun Google lalu ulangi (butuh prompt=consent)"
        )
    save_token(path, token)
    return token
