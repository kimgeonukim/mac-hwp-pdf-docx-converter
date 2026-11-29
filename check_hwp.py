"""한글(HWP) 파일 변환 품질 점검 도구. 문서 내용은 출력하지 않고 수치만 보여 준다.

사용: .venv/bin/python check_hwp.py 파일1.hwp 파일2.hwp ...

점검 항목
  변환     PDF / DOCX / HWPX 변환이 에러 없이 끝나는지
  글자일치 미리보기 글(PrvText)의 4글자 조각 중 변환 PDF에 있는 비율(순서에 민감, 표에서 낮게 나올 수 있음)
  문자포함 미리보기 글의 글자 중 변환 PDF에 개수까지 있는 비율(순서 무관)
  전체문자 문서 **전체** 글(표, 글상자, 머리말 포함)의 글자 중 변환 PDF에 있는 비율. 누락 판단의 주 지표
  그림     HWP 안의 이미지 파일 수(BinData) 대비 PDF 첫 쪽들에서 찾은 이미지 수
  HWPX     hwpx-validate / hwpx-validate-package 통과 여부
  쪽수     원본 문서가 기록한 쪽 수 대비 변환 PDF 쪽 수
"""
from __future__ import annotations

import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import olefile
import pymupdf

from docconv.engine import ConversionError, convert

ROOT = Path(__file__).resolve().parent
VALIDATE = ROOT / ".venv" / "bin" / "hwpx-validate"
VALIDATE_PKG = ROOT / ".venv" / "bin" / "hwpx-validate-package"


_LOOKALIKE = str.maketrans({
    "\u2024": ".", "\u00b7": ".", "\u2022": ".", "\uff65": ".", "\u30fb": ".", "\u318d": ".",
    "\uff62": "[", "\uff63": "]", "\u300c": "[", "\u300d": "]", "\u300e": "[", "\u300f": "]",
    "\uff08": "(", "\uff09": ")", "\u25e6": "o", "\u25cb": "o",
})


def _norm(s: str) -> str:
    # PrvText는 표 칸마다 <, > 표시를 끼워 넣으므로 공백, 제어문자와 함께 걷어낸다.
    # 글꼴에 따라 모양만 다른 문장부호(가운뎃점, 낫표 등)는 같은 글자로 본다.
    return re.sub(r"[\s\u3000\x00-\x1f<>]+", "", s.translate(_LOOKALIKE))


def _preview_text(ole: olefile.OleFileIO) -> str:
    if not ole.exists("PrvText"):
        return ""
    return _norm(ole.openstream("PrvText").read().decode("utf-16-le", "ignore"))


def _orig_pages(ole: olefile.OleFileIO) -> int | None:
    """HwpSummaryInformation의 쪽 수(속성 14). 없으면 None."""
    try:
        n = ole.getproperties("\x05HwpSummaryInformation").get(14)
        return n or None  # 0으로 기록된 문서가 많아 믿을 수 없다
    except Exception:
        return None


def _grams(s: str, n: int = 4) -> set[str]:
    return {s[i : i + n] for i in range(len(s) - n + 1)}


def _char_overlap(a: str, b: str) -> float:
    """a의 글자 중 b에도 (개수까지) 있는 비율. 글자 순서와 무관하다."""
    from collections import Counter

    ca, cb = Counter(a), Counter(b)
    return sum(min(n, cb[c]) for c, n in ca.items()) / len(a) if a else 1.0


def _all_text(ole: olefile.OleFileIO) -> str:
    """본문의 모든 문단 글(표, 글상자, 머리말 안 포함)을 변환기와 무관하게 센다."""
    import zlib

    from docconv.hwp_reader import _chars, _records

    hdr = ole.openstream("FileHeader").read()
    compressed = bool(struct.unpack_from("<I", hdr, 36)[0] & 1)
    out = []
    for e in ole.listdir():
        if e[0] != "BodyText":
            continue
        raw = ole.openstream("/".join(e)).read()
        for r in _records(zlib.decompress(raw, -15) if compressed else raw):
            if r.tag == 0x43:  # PARA_TEXT: 트리 위치와 상관없이 전부
                out.append("".join(c for _, c in _chars(r.data)))
    return _norm("".join(out))


def _passed(cmd: list[str]) -> bool:
    r = subprocess.run(cmd, capture_output=True, text=True)
    return "passed" in (r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else False


def check(path: Path) -> dict:
    out: dict = {"파일": path.name[:28]}
    ole = olefile.OleFileIO(str(path))
    bins = [e for e in ole.listdir() if e[0] == "BinData"]
    prv = _preview_text(ole)
    full = _all_text(ole)
    out["원본쪽수"] = _orig_pages(ole)
    out["원본이미지"] = len(bins)

    with tempfile.TemporaryDirectory() as tmp:
        res = {}
        for ext in ("pdf", "docx", "hwpx"):
            try:
                res[ext] = convert(path, ext, Path(tmp) / ext)
            except (ConversionError, Exception) as e:  # noqa: BLE001
                res[ext] = None
                out[f"{ext}오류"] = f"{type(e).__name__}: {str(e)[:60]}"
        out["변환"] = "".join(("O" if res[e] else "X") for e in ("pdf", "docx", "hwpx"))

        if res["pdf"]:
            doc = pymupdf.open(str(res["pdf"]))
            text = _norm("".join(p.get_text() for p in doc))
            g = _grams(prv)
            out["글자일치"] = f"{len(g & _grams(text)) / len(g):.0%}" if g else "미리보기없음"
            out["문자포함"] = f"{_char_overlap(prv, text):.0%}" if prv else "미리보기없음"
            out["전체문자"] = f"{_char_overlap(full, text):.0%}({len(full)}자)" if full else "글없음"
            out["PDF쪽수"] = len(doc)
            out["PDF이미지"] = sum(len(p.get_image_info()) for p in doc)
        if res["hwpx"]:
            out["HWPX검증"] = "통과" if (_passed([str(VALIDATE), str(res["hwpx"])])
                                       and _passed([str(VALIDATE_PKG), str(res["hwpx"])])) else "실패"
    return out


def main() -> None:
    paths = [Path(a).expanduser() for a in sys.argv[1:]]
    if not paths:
        print(__doc__)
        return
    for p in paths:
        try:
            r = check(p)
        except Exception as e:  # noqa: BLE001
            r = {"파일": p.name[:28], "오류": f"{type(e).__name__}: {str(e)[:80]}"}
        print(" | ".join(f"{k}={v}" for k, v in r.items()))


if __name__ == "__main__":
    main()
