"""테두리 굵기·종류 변환 도우미 (한글/HWPX/DOCX 공통)."""
from __future__ import annotations

# 한글이 허용하는 굵기(mm). HWPX는 "0.12 mm" 문자열, HWP 바이너리는 이 목록의 번호.
WIDTHS_MM = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
PT_PER_MM = 72 / 25.4


def snap_mm(pt: float) -> float:
    mm = pt / PT_PER_MM
    return min(WIDTHS_MM, key=lambda w: abs(w - mm))


def mm_to_pt(mm: float) -> float:
    return mm * PT_PER_MM


# 모델 style <-> HWPX type
STYLE_TO_HWPX = {"solid": "SOLID", "dash": "DASH", "dot": "DOT", "dashdot": "DASH_DOT", "double": "DOUBLE_SLIM"}
HWPX_TO_STYLE = {
    "SOLID": "solid", "DASH": "dash", "LONG_DASH": "dash", "DOT": "dot", "CIRCLE": "dot",
    "DASH_DOT": "dashdot", "DASH_DOT_DOT": "dashdot",
    "DOUBLE_SLIM": "double", "SLIM_THICK": "double", "THICK_SLIM": "double", "SLIM_THICK_SLIM": "double",
}
# 모델 style <-> DOCX w:val
STYLE_TO_DOCX = {"solid": "single", "dash": "dashed", "dot": "dotted", "dashdot": "dotDash", "double": "double"}
DOCX_TO_STYLE = {
    "single": "solid", "thick": "solid", "dashed": "dash", "dashSmallGap": "dash", "dotted": "dot",
    "dotDash": "dashdot", "dotDotDash": "dashdot", "double": "double", "thinThickSmallGap": "double",
    "thickThinSmallGap": "double", "triple": "double",
}
