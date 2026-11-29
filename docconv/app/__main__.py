"""DocConv 편집기 실행.

    python -m docconv.app [파일]           네이티브 창으로 연다
    python -m docconv.app --browser [파일]  창 없이 서버만 띄우고 주소를 출력한다(개발·검증용)
"""
from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

from .server import make_server


class NativeApi:
    """pywebview가 JS에 노출하는 네이티브 파일 대화상자."""

    def __init__(self) -> None:
        self.window = None

    def pick_open(self):
        import webview

        r = self.window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=False,
            file_types=("문서 (*.hwp;*.hwpx;*.docx;*.pdf)", "모든 파일 (*.*)"),
        )
        return r[0] if r else None

    def pick_save(self, name: str, ext: str):
        import webview

        r = self.window.create_file_dialog(webview.SAVE_DIALOG, save_filename=name)
        if not r:
            return None
        path = r if isinstance(r, str) else r[0]
        return path if path.lower().endswith("." + ext) else f"{path}.{ext}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="docconv.app")
    ap.add_argument("file", nargs="?", help="시작할 때 열 파일")
    ap.add_argument("--browser", action="store_true", help="창 없이 서버만 실행(개발·검증용)")
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args(argv)

    httpd, editor = make_server(a.port)
    if a.file:
        editor.startup = str(Path(a.file).expanduser().resolve())
    url = f"http://127.0.0.1:{editor.port}/"

    if a.browser:
        print(url, flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0

    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    import webview

    api = NativeApi()
    api.window = webview.create_window("DocConv", url, js_api=api, width=1180, height=860, min_size=(720, 520))
    webview.start()
    httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
