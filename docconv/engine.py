"""문서 변환 엔진: DOCX / PDF / HWP / HWPX 간 변환."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

def _find_soffice() -> str | None:
    """LibreOffice 실행 파일. Finder에서 연 앱은 PATH에 Homebrew 경로가 없으므로 직접 찾는다."""
    for cand in ("/Applications/LibreOffice.app/Contents/MacOS/soffice", "/opt/homebrew/bin/soffice",
                 "/usr/local/bin/soffice"):
        if Path(cand).exists():
            return cand
    return shutil.which("soffice")


SOFFICE = _find_soffice()
DATA = Path(__file__).resolve().parent / "data"
# 변환 전용 LibreOffice 프로필(열려 있는 LibreOffice와 충돌하지 않도록 분리). 앱 안은 쓰기 금지라 사용자 폴더에 둔다.
PROFILE = Path(os.environ.get("DOCCONV_PROFILE") or Path.home() / "Library/Application Support/DocConv/lo-profile")
# 이 LibreOffice 빌드는 fontconfig 설정이 없어 시스템 폰트를 못 찾는다 -> 명시적으로 지정
FONTCONFIG = DATA / "fonts.conf"

# 지원 경로: (원본 확장자, 결과 확장자) -> 변환 함수 이름
ROUTES: dict[tuple[str, str], str] = {
    ("docx", "pdf"): "_office_to_pdf",
    ("pdf", "docx"): "_pdf_to_docx",
    ("hwp", "docx"): "_model_to_docx",
    ("hwp", "pdf"): "_model_to_pdf",
    ("hwp", "hwpx"): "_model_to_hwpx",
    ("hwpx", "docx"): "_model_to_docx",
    ("hwpx", "pdf"): "_model_to_pdf",
    ("docx", "hwpx"): "_model_to_hwpx",
    ("pdf", "hwpx"): "_pdf_to_hwpx",
}


class ConversionError(RuntimeError):
    pass


def supported_targets(src: Path) -> list[str]:
    ext = src.suffix.lower().lstrip(".")
    return sorted(dst for (s, dst) in ROUTES if s == ext)


def convert(src: Path, dst_ext: str, out_dir: Path | None = None) -> Path:
    src = Path(src).expanduser().resolve()
    if not src.is_file():
        raise ConversionError(f"파일이 없습니다: {src}")
    src_ext = src.suffix.lower().lstrip(".")
    dst_ext = dst_ext.lower().lstrip(".")
    fn_name = ROUTES.get((src_ext, dst_ext))
    if fn_name is None:
        raise ConversionError(f"지원하지 않는 변환입니다: {src_ext} -> {dst_ext}")
    out_dir = Path(out_dir).expanduser().resolve() if out_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{src.stem}.{dst_ext}"
    globals()[fn_name](src, dst)
    if not dst.is_file() or dst.stat().st_size == 0:
        raise ConversionError(f"변환 결과가 비어 있습니다: {dst}")
    return dst


def _soffice(src: Path, dst: Path, target_filter: str) -> None:
    if not SOFFICE:
        raise ConversionError("PDF를 만들려면 LibreOffice가 필요합니다. libreoffice.org에서 설치한 뒤 다시 시도하세요.")
    PROFILE.mkdir(parents=True, exist_ok=True)
    # 독립 프로필을 써서 열려 있는 LibreOffice와 충돌하지 않게 한다.
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [
            SOFFICE,
            f"-env:UserInstallation={PROFILE.as_uri()}",  # 경로의 공백 등은 URL 인코딩이 필요하다
            "--headless", "--convert-to", target_filter,
            "--outdir", tmp, str(src),
        ]
        env = {**os.environ, "FONTCONFIG_FILE": str(FONTCONFIG)}
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
        produced = Path(tmp) / f"{src.stem}.{dst.suffix.lstrip('.')}"
        if not produced.is_file():
            raise ConversionError(
                f"LibreOffice 변환 실패 (코드 {r.returncode}): {r.stderr.strip() or r.stdout.strip()}"
            )
        shutil.move(str(produced), dst)


def _office_to_pdf(src: Path, dst: Path) -> None:
    _soffice(src, dst, "pdf")


def _office_to_docx(src: Path, dst: Path) -> None:
    _soffice(src, dst, "docx")


def _pdf_to_docx(src: Path, dst: Path) -> None:
    from pdf2docx import Converter

    cv = Converter(str(src))
    try:
        cv.convert(str(dst))
    finally:
        cv.close()


def _load_model(src: Path):
    """원본 형식에 맞는 리더로 중간 문서 모델을 만든다."""
    from .docx_reader import read_docx
    from .hwp_reader import HwpError, read_hwp
    from .hwpx_reader import HwpxError, read_hwpx

    readers = {"hwp": read_hwp, "hwpx": read_hwpx, "docx": read_docx}
    try:
        return readers[src.suffix.lower().lstrip(".")](src)
    except (HwpError, HwpxError) as e:
        raise ConversionError(str(e)) from e


def _model_to_docx(src: Path, dst: Path, font: str | None = None) -> None:
    from .docx_writer import write_docx

    write_docx(_load_model(src), dst, font)


def _model_to_hwpx(src: Path, dst: Path) -> None:
    from .hwpx_writer import write_hwpx

    write_hwpx(_load_model(src), dst)


def _model_to_pdf(src: Path, dst: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mid = Path(tmp) / f"{src.stem}.docx"
        # 이 맥의 LibreOffice가 PDF에 한글을 그릴 수 있는 폰트로 강제한다
        _model_to_docx(src, mid, font="Apple SD Gothic Neo")
        _soffice(mid, dst, "pdf")


def _pdf_to_hwpx(src: Path, dst: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mid = Path(tmp) / f"{src.stem}.docx"
        _pdf_to_docx(src, mid)
        _model_to_hwpx(mid, dst)


# ---------------------------------------------------------------- 편집기용 진입점

EDITABLE = ("hwp", "hwpx", "docx", "pdf")
EXPORTABLE = ("pdf", "docx", "hwpx")


def open_model(src: Path):
    """편집기에 열 문서를 중간 모델로 읽는다. PDF는 구조를 추정해 읽으므로 품질이 낮다."""
    src = Path(src).expanduser().resolve()
    ext = src.suffix.lower().lstrip(".")
    if ext not in EDITABLE:
        raise ConversionError(f"열 수 없는 형식입니다: .{ext}")
    if not src.is_file():
        raise ConversionError(f"파일이 없습니다: {src}")
    if ext == "pdf":
        from .docx_reader import read_docx

        with tempfile.TemporaryDirectory() as tmp:
            mid = Path(tmp) / f"{src.stem}.docx"
            _pdf_to_docx(src, mid)
            return read_docx(mid)
    return _load_model(src)


def export_model(doc, dst: Path) -> Path:
    """편집된 모델을 dst 확장자(pdf/docx/hwpx)에 맞춰 새 파일로 저장한다."""
    dst = Path(dst).expanduser()
    ext = dst.suffix.lower().lstrip(".")
    if ext not in EXPORTABLE:
        raise ConversionError(f"내보낼 수 없는 형식입니다: .{ext}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if ext == "docx":
        from .docx_writer import write_docx

        write_docx(doc, dst)
    elif ext == "hwpx":
        from .hwpx_writer import write_hwpx

        write_hwpx(doc, dst)
    else:
        from .docx_writer import write_docx

        with tempfile.TemporaryDirectory() as tmp:
            mid = Path(tmp) / f"{dst.stem}.docx"
            write_docx(doc, mid, font="Apple SD Gothic Neo")  # 이 맥의 LibreOffice가 한글을 그리는 폰트
            _soffice(mid, dst, "pdf")
    if not dst.is_file() or dst.stat().st_size == 0:
        raise ConversionError(f"저장 결과가 비어 있습니다: {dst}")
    return dst
