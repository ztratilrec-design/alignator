import json
import shutil
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from alignator.formats import mqxlz
from alignator.server import Session, make_handler

FIX = Path(__file__).parent / "fixtures" / "ecb_gc210625_en_cs.mqxlz"


def start(tmp_path):
    f = tmp_path / "c.mqxlz"
    shutil.copy(FIX, f)
    s = Session(str(f), user="t")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f, s, httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def call(base, path, body=None, host=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null") if "json" in r.headers.get("Content-Type", "") else None
    except urllib.error.HTTPError as e:
        return e.code, None


def test_api_flow(tmp_path):
    f, s, httpd, base = start(tmp_path)
    try:
        st, d = call(base, "/api/state")
        assert st == 200 and d["total"] == 837
        st, v = call(base, "/api/view?sev=1&ctx=0")
        assert 708 in v["hits"]
        st, r = call(base, "/api/rows", {"rows": [708]})
        assert r["rows"][0]["s"] is None and r["rows"][0]["f"][0][0] == "EMPTY_SOURCE"
        st, d = call(base, "/api/op", {"op": "join", "args": {"i": 708, "side": "t"}})
        assert d["ok"] and d["state"]["total"] == 836
        # checks were updated for the edited region
        st, v = call(base, "/api/view?sev=1&ctx=0")
        assert 708 not in v["hits"]
        # formatting tags from the client
        st, d = call(base, "/api/op", {"op": "edit", "args": {"i": 1, "side": "s", "tokens": [
            "The ", {"new": "open", "name": "b"}, "European", {"new": "close", "name": "b"}, " Central Bank."]}})
        assert d["ok"]
        st, d = call(base, "/api/op", {"op": "header", "args": {"finished": True, "description": "x"}})
        st, d = call(base, "/api/save", {})
        assert d["ok"] and (tmp_path / "c.mqxlz.bak").exists()
        doc = mqxlz.read(f)
        assert doc.finished and doc.description == "x" and len(doc.pairs) == 836
        assert "&lt;b&gt;" in doc.pairs[1].raw or "&lt;b&gt;" in mqxlz.dumps(doc)
        st, d = call(base, "/api/op", {"op": "split", "args": {"i": 0, "side": "s", "pos": 0}})
        assert st == 400
    finally:
        httpd.shutdown()


def test_rejects_foreign_host(tmp_path):
    f, s, httpd, base = start(tmp_path)
    try:
        st, _ = call(base, "/api/state", host="attacker.example")
        assert st == 403
    finally:
        httpd.shutdown()


def test_file_open_and_save_as(tmp_path):
    from alignator.server import App
    shutil.copy(FIX, tmp_path / "a.mqxlz")
    (tmp_path / "sub").mkdir()
    app = App(None, user="t", start_dir=str(tmp_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        st, d = call(base, "/api/state")
        assert d["empty"]
        st, d = call(base, "/api/ls")
        assert d["dirs"] == ["sub"] and [f["name"] for f in d["files"]] == ["a.mqxlz"]
        st, d = call(base, "/api/open", {"path": str(tmp_path / "a.mqxlz")})
        assert d["ok"] and d["state"]["total"] == 837
        call(base, "/api/op", {"op": "join", "args": {"i": 708, "side": "t"}})
        st, _ = call(base, "/api/open", {"path": str(tmp_path / "a.mqxlz")})
        assert st == 400   # unsaved changes
        st, d = call(base, "/api/save", {"path": str(tmp_path / "sub" / "b")})
        assert d["ok"] and d["path"].endswith("b.mqxlz") and len(mqxlz.read(d["path"]).pairs) == 836
        assert len(mqxlz.read(tmp_path / "a.mqxlz").pairs) == 837   # original untouched
    finally:
        httpd.shutdown()
