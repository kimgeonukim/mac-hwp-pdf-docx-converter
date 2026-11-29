import argparse
import sys
from pathlib import Path

from .engine import ConversionError, convert, supported_targets


def main() -> int:
    p = argparse.ArgumentParser(prog="docconv", description="DOCX/PDF/HWP 변환기")
    p.add_argument("input", type=Path)
    p.add_argument("to", help="결과 형식 (pdf, docx, hwpx)")
    p.add_argument("-o", "--out-dir", type=Path)
    a = p.parse_args()
    try:
        out = convert(a.input, a.to, a.out_dir)
    except ConversionError as e:
        print(f"오류: {e}", file=sys.stderr)
        print(f"이 파일의 가능한 변환: {supported_targets(a.input) or '없음'}", file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
