"""편집기 로컬 서버. 127.0.0.1에서만 열리고, 요청마다 실행 때 만든 비밀 토큰을 확인한다.

토큰이 없으면 같은 컴퓨터의 다른 웹페이지가 localhost로 요청을 보내 사용자의 파일을 읽거나 쓸 수 있다.
"""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import sys
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..engine import ConversionError, export_model, open_model
from ..htmlmap import html_to_model, model_to_html

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 200 * 1024 * 1024  # 그림이 든 큰 문서의 HTML을 받아야 한다


class Session:
    def __init__(self, path: Path, doc):
        self.path, self.doc = path, doc


class Editor:
    """서버 상태: 토큰과 열린 문서 세션."""

    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(24)
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()
        self.port = 0
        self.startup = ""  # 실행할 때 지정한 파일 경로

    # --- API ---------------------------------------------------------
    def open(self, path: str) -> dict:
        p = Path(path).expanduser()
        doc = open_model(p)
        sid = uuid.uuid4().hex
        with self.lock:
            self.sessions[sid] = Session(p.resolve(), doc)
        pg = doc.page
        return {
            "sid": sid,
            "name": p.name,
            "html": model_to_html(doc),
            "page": {"width": pg.width, "height": pg.height, "left": pg.left, "right": pg.right,
                     "top": pg.top, "bottom": pg.bottom, "header": pg.header, "footer": pg.footer},
        }

    def export(self, sid: str, html: str, path: str) -> dict:
        with self.lock:
            sess = self.sessions.get(sid)
        if sess is None:
            raise ConversionError("열린 문서가 없습니다. 파일을 다시 열어 주세요.")
        dst = Path(path).expanduser()
        if dst.resolve() == sess.path:
            raise ConversionError("원본 파일과 같은 경로입니다. 원본은 바꾸지 않으니 다른 이름으로 저장하세요.")
        edited = html_to_model(sess.doc, html)
        out = export_model(edited, dst)
        return {"path": str(out), "bytes": out.stat().st_size}


class Handler(BaseHTTPRequestHandler):
    editor: Editor  # 서브클래스에서 지정

    server_version = "DocConv"

    def log_message(self, fmt, *args):
        # 평소에는 조용히. DOCCONV_DEBUG=1이면 요청과 User-Agent를 stderr에 적는다(창이 페이지를 불러왔는지 확인용).
        if os.environ.get("DOCCONV_DEBUG"):
            ua = (self.headers.get("User-Agent") or "")[:60]
            print(f"[req] {self.command} {self.path.split('?')[0]} <- {ua}", file=sys.stderr, flush=True)

    # --- 보안 ----------------------------------------------------------
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _token_ok(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Token", ""), self.editor.token)

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    # --- 라우팅 ----------------------------------------------------------
    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json(403, {"error": "허용되지 않은 호스트"})
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            import html as _html

            page = (STATIC / "index.html").read_text(encoding="utf-8")
            page = page.replace("__TOKEN__", self.editor.token).replace("__STARTUP__", _html.escape(self.editor.startup, quote=True))
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if path.startswith("/static/"):
            f = (STATIC / path[len("/static/"):]).resolve()
            if STATIC.resolve() in f.parents and f.is_file():
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                return self._send(200, f.read_bytes(), ctype)
        return self._json(404, {"error": "찾을 수 없음"})

    def do_POST(self) -> None:
        if not self._host_ok() or not self._token_ok():
            return self._json(403, {"error": "허용되지 않은 요청"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._json(413, {"error": "문서가 너무 큽니다"})
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/open":
                return self._json(200, self.editor.open(data["path"]))
            if self.path == "/api/export":
                return self._json(200, self.editor.export(data["sid"], data["html"], data["path"]))
            return self._json(404, {"error": "알 수 없는 요청"})
        except ConversionError as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001 - 사용자에게 보여 줄 메시지로 바꾼다
            traceback.print_exc()
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})


def make_server(port: int = 0) -> tuple[ThreadingHTTPServer, Editor]:
    editor = Editor()

    class _H(Handler):
        pass

    _H.editor = editor
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _H)
    editor.port = httpd.server_address[1]
    return httpd, editor
