"""Local editor: a small HTTP server (standard library only) plus a browser UI.

    alignator edit corpus.mqxlz

The document lives in this process; the page asks for rows and sends
operations. Nothing leaves the computer: the server listens on 127.0.0.1.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import webbrowser
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .check import Checker
from .formats import read, write
from .model import BiDoc, Tag, link_kind
from .ops import Editor, OpError
from . import preview

FORMAT_TAGS = {"b": "b", "i": "i", "u": "u"}


class Session:
    def __init__(self, path: str, user: str | None = None):
        self.path = Path(path)
        self.doc: BiDoc = read(path)
        self.editor = Editor(self.doc, user=user)
        self.checker = Checker(self.doc)
        self.checker.run()
        self.editor.listeners.append(self._on_change)
        self.lock = threading.RLock()
        self._mi: dict | None = None

    # keep checks and the cross-link index in step with edits
    def _on_change(self, changes) -> None:
        for c in changes:
            self.checker.splice(c.lo, len(c.old), len(c.new))
        self._mi = None

    def meta_index(self) -> dict:
        if self._mi is None:
            mi = {}
            for i, p in enumerate(self.doc.pairs):
                for side in (p.source, p.target):
                    if side.meta.get("id"):
                        mi[side.meta["id"]] = i
            self._mi = mi
        return self._mi

    # ------------------------------------------------------------- views
    def state(self) -> dict:
        d, ed = self.doc, self.editor
        codes = Counter(f.code for r in self.checker.results for f in r.flags)
        kinds = Counter(link_kind(p) for p in d.pairs)
        n_comments = sum(1 for p in d.pairs if p.notes)
        return {"name": d.name, "file": str(self.path), "source_lang": d.source_lang,
                "target_lang": d.target_lang, "description": d.description, "keywords": d.keywords,
                "finished": d.finished, "total": len(d.pairs), "modified": ed.modified,
                "undo": ed.undo_stack[-1][0] if ed.undo_stack else None,
                "redo": ed.redo_stack[-1][0] if ed.redo_stack else None,
                "codes": dict(codes.most_common()), "kinds": dict(kinds), "user": ed.user,
                "comments": n_comments,
                "version": __version__, "flavor": d.container.get("flavor", "alignment"),
                "style": d.container.get("style", "html"),
                "has_finished": 'mq:finished="' in d.container.get("prefix", "")[:3000],
                "has_preview": preview.template(d) is not None}

    def view(self, q: str, side: str, sev: int, codes: set[str], kinds: set[str], ctx: int,
             comments: bool = False) -> dict:
        q = q.lower()
        res = self.checker.results
        pairs = self.doc.pairs
        hits = []
        for i, p in enumerate(pairs):
            if kinds and link_kind(p) not in kinds:
                continue
            if comments and not p.notes:
                continue
            if sev > 0 or codes:
                fl = [f for f in res[i].flags if (not codes or f.code in codes)]
                if not any(f.severity >= max(sev, 1) for f in fl):
                    continue
            if q:
                s = self.checker.src[i].lower() if side != "t" else ""
                t = self.checker.tgt[i].lower() if side != "s" else ""
                if q not in s and q not in t:
                    continue
            hits.append(i)
        if ctx and (sev > 0 or codes or q or kinds or comments):
            keep = set()
            for i in hits:
                keep.update(range(max(0, i - ctx), min(len(pairs), i + ctx + 1)))
            rows = sorted(keep)
        else:
            rows = hits
        return {"rows": rows, "hits": hits}

    def rows(self, idx: list[int]) -> list[dict]:
        mi = self.meta_index()
        out = []
        n = len(self.doc.pairs)
        for i in idx:
            if not 0 <= i < n:
                continue
            p = self.doc.pairs[i]
            kind = link_kind(p)
            cp = p.attrs.get("mq:crosspair")
            out.append({
                "i": i, "kind": kind,
                "s": _tokens(p.source) if p.source.present else None,
                # an untranslated target is an (empty) editable cell, not a missing segment
                "t": _tokens(p.target) if (p.target.present or kind == "untranslated") else None,
                "cp": mi.get(cp) if (cp and kind == "cross") else None,
                "conf": p.attrs.get("mq:confidence"),
                "sp": p.source.meta.get("structpos") or p.target.meta.get("structpos") or "",
                "f": [[f.code, f.severity, f.message, f.suggestion] for f in self.checker.results[i].flags],
                "cm": preview.comments(p),
                "who": " · ".join(x for x in (p.attrs.get("mq:status"), p.attrs.get("mq:modifyingusername"),
                                             (p.attrs.get("mq:lastmodificationtime") or "")[:16].replace("T", " ")) if x),
            })
        return out

    # ---------------------------------------------------------- operations
    def op(self, name: str, a: dict) -> dict:
        ed = self.editor
        side = a.get("side", "s")
        if name == "split":
            return ed.split(int(a["i"]), side, int(a["pos"]))
        if name == "join":
            return ed.join(int(a["i"]), side)
        if name in ("link", "cross"):
            return ed.link(int(a["s"]), int(a["t"]), kind="cross" if name == "cross" else "pair")
        if name == "unlink":
            return ed.unlink(int(a["i"]), side)
        if name == "insertion":
            return ed.insertion(int(a["i"]), side)
        if name == "confirm_all":
            return ed.confirm_all()
        if name == "edit":
            i = int(a["i"])
            p = self.doc.pairs[i]
            old = (p.source if side == "s" else p.target).tokens
            other = (p.target if side == "s" else p.source).tokens
            style = self.doc.container.get("style", "html")
            return ed.edit(i, side, _from_client(a["tokens"], old, other, style))
        if name == "comment":
            return ed.set_comment(int(a["i"]), str(a.get("text", "")))
        if name == "nbsp":
            return ed.nbsp_to_char(a.get("rows"))
        if name == "header":
            kw = a.get("keywords")
            if isinstance(kw, str):
                kw = [k.strip() for k in kw.split(",") if k.strip()]
            return ed.set_header(finished=a.get("finished"), keywords=kw, description=a.get("description"))
        if name == "undo":
            return ed.undo()
        if name == "redo":
            return ed.redo()
        raise OpError(f"Unknown operation: {name}")

    def save(self, path: str | None = None) -> str:
        target = Path(path) if path else self.path
        if target.resolve() == self.path.resolve():
            bak = self.path.with_name(self.path.name + ".bak")
            if not bak.exists():
                shutil.copy2(self.path, bak)   # keep the very first original
        tmp = target.with_name(target.stem + ".saving" + target.suffix)
        write(self.doc, tmp)
        os.replace(tmp, target)
        self.editor.saved_depth = len(self.editor.undo_stack)
        return str(target)


SUPPORTED = (".mqxlz",)


class App:
    """Holds the open document (if any) and serves File > Open / Save as."""

    def __init__(self, session: Session | None = None, user: str | None = None, start_dir: str | None = None):
        self.session = session
        self.user = user
        self.last_dir = str(session.path.parent) if session else (start_dir or str(Path.home()))
        self.lock = threading.RLock()

    def state(self) -> dict:
        if self.session is None:
            return {"empty": True, "dir": self.last_dir, "version": __version__}
        st = self.session.state()
        st["dir"] = self.last_dir
        return st

    def open(self, path: str, force: bool = False) -> dict:
        p = Path(path).expanduser()
        if not p.is_file():
            raise OpError(f"File not found: {p}")
        if p.suffix.lower() not in SUPPORTED:
            raise OpError(f"Unsupported file type: {p.suffix} (supported: {', '.join(SUPPORTED)})")
        if self.session and self.session.editor.modified and not force:
            raise OpError("UNSAVED")
        self.session = Session(str(p), user=self.user)
        self.last_dir = str(p.parent)
        return self.state()

    def ls(self, path: str | None) -> dict:
        base = Path(path).expanduser() if path else Path(self.last_dir)
        if not base.is_dir():
            base = Path.home()
        base = base.resolve()
        dirs, files = [], []
        try:
            for e in sorted(base.iterdir(), key=lambda x: x.name.lower()):
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        dirs.append(e.name)
                    elif e.suffix.lower() in SUPPORTED:
                        files.append({"name": e.name, "size": e.stat().st_size})
                except OSError:
                    continue
        except OSError as ex:
            raise OpError(f"Cannot read folder: {ex}")
        drives = []
        if sys.platform.startswith("win"):
            import string
            drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        parent = str(base.parent) if base.parent != base else None
        return {"path": str(base), "parent": parent, "dirs": dirs, "files": files, "drives": drives,
                "sep": os.sep}


def _is_format_tag(t: Tag) -> bool:
    """memoQ formatting (bold/italic/underline from Word etc.): memoQ shows it as
    formatted text, not as a tag."""
    return "ctype" in t.attrs or (t.kind in ("open", "close") and t.content == "{}")


def _tokens(side) -> list:
    return [t if isinstance(t, str) else [t.kind, t.name, t.content, 1 if _is_format_tag(t) else 0]
            for t in side.tokens]


def _from_client(items: list, old: list, other: list | None = None, style: str = "html") -> list:
    """Client tokens: text strings; {"k": n} = n-th token of the old segment
    (an existing tag); {"src": n} = copy of the n-th token of the other side
    (F9 / Alt+F9); {"new": "open"|"close", "name": "b"} = new formatting tag."""
    out = []
    for x in items:
        if isinstance(x, str):
            out.append(x)
        elif "k" in x:
            t = old[int(x["k"])]
            if not isinstance(t, Tag):
                raise OpError("Invalid tag reference.")
            out.append(t)
        elif "src" in x:
            t = (other or [])[int(x["src"])]
            if not isinstance(t, Tag):
                raise OpError("Invalid tag reference.")
            a = {k: v for k, v in t.attrs.items() if k in ("elem", "ctype", "id", "val")}
            a["pk"] = "src:" + (t.attrs.get("rid") or t.attrs.get("id") or t.name)
            a["pair"] = "rid" if "rid" in t.attrs else "id"   # how the source pairs bpt/ept
            out.append(Tag(kind=t.kind, name=t.name, content=t.content, attrs=a))
        elif x.get("new") in ("open", "close"):
            name = FORMAT_TAGS.get(x.get("name"))
            if not name:
                raise OpError("Unknown formatting.")
            if style == "ctype":
                content = "{}"
            else:
                content = f"<{name}>" if x["new"] == "open" else f"</{name}>"
            out.append(Tag(kind=x["new"], name=name, content=content))
    return out


# ------------------------------------------------------------------ HTTP
def make_handler(app):
    if isinstance(app, Session):
        app = App(app)
    page = resources.files("alignator.editor").joinpath("editor.html").read_bytes()

    def need():
        if app.session is None:
            raise OpError("No file is open. Use File > Open.")
        return app.session

    class Handler(BaseHTTPRequestHandler):
        server_version = "Alignator/" + __version__

        def log_message(self, fmt, *args):  # quiet
            pass

        def _json(self, data, status=HTTPStatus.OK):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _local_only(self) -> bool:
            # refuse requests from other web pages (DNS rebinding / CSRF)
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost"):
                self.send_error(HTTPStatus.FORBIDDEN)
                return False
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
                self.send_error(HTTPStatus.FORBIDDEN)
                return False
            return True

        def do_GET(self):
            if not self._local_only():
                return
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return
            qs = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                with app.lock:
                    if u.path == "/api/state":
                        return self._json(app.state())
                    if u.path == "/api/preview":
                        return self._json({"html": preview.render(need().doc, qs.get("side", "t"))})
                    if u.path == "/api/ls":
                        return self._json(app.ls(qs.get("path")))
                    if u.path == "/api/view":
                        codes = set(filter(None, qs.get("codes", "").split(",")))
                        kinds = set(filter(None, qs.get("kinds", "").split(",")))
                        return self._json(need().view(qs.get("q", ""), qs.get("side", "b"), int(qs.get("sev", 0)),
                                                      codes, kinds, int(qs.get("ctx", 0)), qs.get("cm") == "1"))
            except OpError as e:
                return self._json({"ok": False, "error": str(e)}, HTTPStatus.BAD_REQUEST)
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            if not self._local_only():
                return
            u = urlparse(self.path)
            try:
                body = self._body()
                with app.lock:
                    if u.path == "/api/open":
                        return self._json({"ok": True, "state": app.open(body.get("path", ""), bool(body.get("force")))})
                    if u.path == "/api/rows":
                        return self._json({"rows": need().rows(body.get("rows", []))})
                    if u.path == "/api/op":
                        res = need().op(body.get("op", ""), body.get("args", {}))
                        return self._json({"ok": True, "result": res, "state": app.state()})
                    if u.path == "/api/save":
                        path = body.get("path") or None
                        if path and Path(path).suffix.lower() not in SUPPORTED:
                            path += ".mqxlz"
                        saved = need().save(path)
                        if path:   # Save as: continue editing the new file
                            need().path = Path(saved)
                            app.last_dir = str(Path(saved).parent)
                        return self._json({"ok": True, "path": saved, "state": app.state()})
            except OpError as e:
                return self._json({"ok": False, "error": str(e)}, HTTPStatus.BAD_REQUEST)
            except (KeyError, ValueError, TypeError, OSError) as e:
                return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, HTTPStatus.BAD_REQUEST)
            self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def _browser_app(url: str) -> bool:
    """Open the editor in an app-style window (Edge/Chrome --app): no tabs or
    address bar, and fewer browser shortcuts in the way."""
    import subprocess

    candidates = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")):
            if base:
                candidates += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                               Path(base) / "Google/Chrome/Application/chrome.exe"]
    elif sys.platform == "darwin":
        candidates += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                       Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    else:
        for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    for exe in candidates:
        if exe.exists():
            try:
                subprocess.Popen([str(exe), f"--app={url}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    return False


def serve(path: str | None = None, port: int = 0, open_browser: bool = True, window: bool = False,
          user: str | None = None) -> None:
    session = Session(path, user=user) if path else None
    app = App(session, user=user, start_dir=os.getcwd())
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    what = f"{len(session.doc.pairs)} rows" if session else "no file open"
    print(f"Alignator editor: {url}  ({what})  – press Ctrl+C here to stop")
    if window:
        try:
            import webview  # optional: pip install pywebview
        except ImportError:
            print("pywebview is not installed (pip install pywebview); opening the browser instead.")
            window = False
    if window:
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        webview.create_window("Alignator", url, width=1500, height=950)
        webview.start()
        httpd.shutdown()
        return
    if open_browser and not _browser_app(url):
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.session and app.session.editor.modified:
            print("Note: there were unsaved changes.")
        httpd.server_close()
