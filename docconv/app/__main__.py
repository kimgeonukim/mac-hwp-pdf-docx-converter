"""DocConv 편집기 실행.

    python -m docconv.app [파일]           네이티브 창으로 연다
    python -m docconv.app --browser [파일]  창 없이 서버만 띄우고 주소를 출력한다(개발·검증용)
"""
from __future__ import annotations

import argparse
import os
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


def _listen_for_finder_open(window, editor) -> None:
    """Finder에서 '다음으로 열기'나 더블클릭으로 넘어온 파일을 받는다.

    pywebview의 앱 델리게이트에 application:openFiles: 를 붙인다. 맥은 시작할 때(콜드 스타트)도
    이 메서드로 파일을 넘겨 주므로, 페이지가 뜨기 전에 온 파일은 모아 뒀다가 뜬 뒤에 연다.
    """
    try:
        import json

        import objc
        from webview.platforms import cocoa
    except ImportError:  # 맥이 아니거나 PyObjC가 없으면 건너뛴다
        return

    state = {"loaded": False, "pending": []}

    def open_in_page(path: str) -> None:
        # 앱 델리게이트는 메인 스레드에서 불린다. 거기서 evaluate_js를 기다리면 막히므로 별도 스레드로 보낸다.
        threading.Thread(target=lambda: window.evaluate_js(f"openPath({json.dumps(path)})"), daemon=True).start()

    def on_loaded() -> None:
        state["loaded"] = True
        for p in state["pending"]:
            open_in_page(p)
        state["pending"].clear()

    window.events.loaded += on_loaded

    def application_openFiles_(self, app, filenames):  # noqa: N802
        if os.environ.get("DOCCONV_DEBUG"):
            print(f"[openFiles] {len(filenames)}개", file=sys.stderr, flush=True)
        for path in filenames:
            (open_in_page if state["loaded"] else state["pending"].append)(str(path))
        app.replyToOpenOrPrint_(0)

    cocoa.BrowserView.AppDelegate.application_openFiles_ = objc.selector(
        application_openFiles_, selector=b"application:openFiles:", signature=b"v@:@@"
    )


def _convert_cli(fmt: str, files: list[str]) -> int:
    """Finder 우클릭 '빠른 동작'에서 부른다: 파일마다 같은 폴더에 새 형식으로 저장하고 알림을 띄운다."""
    import subprocess

    from ..engine import ConversionError, convert

    def notify(text: str) -> None:
        subprocess.run(["osascript", "-e", f'display notification "{text}" with title "DocConv"'], check=False)

    ok = 0
    for f in files:
        try:
            out = convert(Path(f), fmt)
            ok += 1
            print(out, flush=True)
        except (ConversionError, Exception) as e:  # noqa: BLE001
            notify(f"{Path(f).name}: {str(e)[:80].replace(chr(34), chr(39))}")
    if ok:
        notify(f"{ok}개 파일을 {fmt.upper()}로 저장했습니다")
    return 0 if ok == len(files) else 1


def main(argv: list[str] | None = None) -> int:
    if argv is None and len(sys.argv) >= 4 and sys.argv[1] == "--convert":
        return _convert_cli(sys.argv[2], sys.argv[3:])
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
    _listen_for_finder_open(api.window, editor)
    webview.start()
    httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
