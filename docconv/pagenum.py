"""'쪽 번호 위치' 설정을 머리말/꼬리말의 쪽 번호 필드 문단으로 표현한다 (HWP, HWPX 공통)."""
from __future__ import annotations

from .model import Document, Paragraph, Run

# 위치 이름 -> (위쪽인가, 정렬)
POSITIONS = {
    "top-left": (True, "left"), "top-center": (True, "center"), "top-right": (True, "right"),
    "bottom-left": (False, "left"), "bottom-center": (False, "center"), "bottom-right": (False, "right"),
}


def add_page_number(doc: Document, position: str, dash: str = "", prefix: str = "", suffix: str = "") -> None:
    top, align = POSITIONS.get(position, (False, "center"))
    size = 10.0
    pre = (dash + " " if dash else "") + prefix
    post = suffix + (" " + dash if dash else "")
    para = Paragraph(align=align, line_spacing=1.6, empty_size=size)
    if pre:
        para.runs.append(Run(pre, size=size))
    para.runs.append(Run("", size=size, field="page"))
    if post:
        para.runs.append(Run(post, size=size))
    (doc.header if top else doc.footer).append(para)
