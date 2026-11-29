"""중간 모델 -> DOCX (서식 포함)."""
from __future__ import annotations

import io
from pathlib import Path

from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from .borders import STYLE_TO_DOCX
from .model import Border, Document, Paragraph, Run, Side, Table

DEFAULT_FONT = "맑은 고딕"
DEFAULT_SIZE = 10.0

_ALIGN = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


class _Ctx:
    """쓰기 옵션. font가 있으면 모든 글자에 그 폰트를 강제한다."""

    def __init__(self, font: str | None):
        self.font = font


def _set_font(run, name: str) -> None:
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rpr.rFonts.set(qn("w:eastAsia"), name)


def _fmt_run(run, r: Run, ctx: _Ctx) -> None:
    _set_font(run, ctx.font or r.font or DEFAULT_FONT)
    run.font.size = Pt(r.size or DEFAULT_SIZE)
    run.bold = r.bold or None
    run.italic = r.italic or None
    run.underline = r.underline or None
    if r.color:
        run.font.color.rgb = RGBColor.from_string(r.color)
    rpr = run._element.get_or_add_rPr()
    after_spacing = ("w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
                     "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang")
    if r.spacing:  # 자간: 글자 크기 대비 % -> twip(1/20pt)
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:val"), str(int(round(r.spacing / 100 * (r.size or DEFAULT_SIZE) * 20))))
        rpr.insert_element_before(sp, *after_spacing)
    if r.scale != 100:  # 장평
        w = OxmlElement("w:w")
        w.set(qn("w:val"), str(r.scale))
        rpr.insert_element_before(w, *after_spacing[1:])


def _mark_size(para, size: float) -> None:
    """빈 문단의 줄 높이는 문단 기호의 글자 크기가 정한다."""
    ppr = para._p.get_or_add_pPr()
    rpr = OxmlElement("w:rPr")
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(round(size * 2))))
    rpr.append(sz)
    ppr.append(rpr)


def _fmt_para(para, p: Paragraph) -> None:
    pf = para.paragraph_format
    para.alignment = _ALIGN.get(p.align, WD_ALIGN_PARAGRAPH.LEFT)
    if p.line_spacing:
        # 한글의 줄 간격은 (비율 x 글자 크기)다. Word의 '배수'는 폰트 고유 줄 높이에 곱해
        # 훨씬 넓어지므로, 정확한 pt 값으로 지정한다.
        size = max((r.size or 0 for r in p.runs), default=0) or p.empty_size or DEFAULT_SIZE
        pf.line_spacing = Pt(round(p.line_spacing * size, 1))
        if p.pictures:  # 정확한 간격이면 그림이 잘린다. 한글처럼 그림에 맞춰 줄이 커지게 한다.
            pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
    pf.space_before = Pt(p.space_before)
    pf.space_after = Pt(p.space_after)
    if p.first_indent < 0:  # 내어쓰기: 첫 줄은 left, 나머지 줄은 left+|indent|
        pf.left_indent = Pt(p.left_indent - p.first_indent)
        pf.first_line_indent = Pt(p.first_indent)
    else:
        pf.left_indent = Pt(p.left_indent)
        pf.first_line_indent = Pt(p.first_indent)


def _fill_paragraph(para, p: Paragraph, ctx: _Ctx) -> None:
    _fmt_para(para, p)
    for r in p.runs:
        if r.field:  # 쪽 번호 필드: 값은 열 때 계산되므로 임시 글자만 넣는다
            run = para.add_run("1")
            _fmt_run(run, r, ctx)
            fld = OxmlElement("w:fldSimple")
            fld.set(qn("w:instr"), " NUMPAGES " if r.field == "pages" else " PAGE ")
            fld.append(run._element)  # p 끝에서 fldSimple 안으로 옮긴다
            para._p.append(fld)
            continue
        for i, line in enumerate(r.text.split("\n")):
            run = para.add_run()
            if i:
                run.add_break()
            run.add_text(line)
            _fmt_run(run, r, ctx)
    for pic in p.pictures:
        para.add_run().add_picture(io.BytesIO(pic.data), width=Pt(pic.width), height=Pt(pic.height))
    if not p.runs and not p.pictures:
        _mark_size(para, p.empty_size or DEFAULT_SIZE)


def _add_paragraph(container, p: Paragraph, ctx: _Ctx) -> None:
    _fill_paragraph(container.add_paragraph(), p, ctx)


def _col_widths(t: Table) -> dict[int, float]:
    w: dict[int, float] = {}
    for c in t.cells:
        if c.colspan == 1 and c.width:
            w.setdefault(c.col, c.width)
    return w


def _set_cell_border(cell, bd: Border | None) -> None:
    """셀 테두리/배경을 쓴다. 선이 없는 변은 명시적으로 nil로 둔다(표 스타일이 덮지 않게)."""
    tcpr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for tag, sd in (("top", bd.top if bd else None), ("left", bd.left if bd else None),
                    ("bottom", bd.bottom if bd else None), ("right", bd.right if bd else None)):
        el = OxmlElement(f"w:{tag}")
        if sd is None:
            el.set(qn("w:val"), "nil")
        else:
            el.set(qn("w:val"), STYLE_TO_DOCX.get(sd.style, "single"))
            el.set(qn("w:sz"), str(max(2, min(96, int(round(sd.width * 8))))))
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), sd.color or "000000")
        borders.append(el)
    tcpr.append(borders)
    if bd and bd.fill:
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), bd.fill)
        tcpr.append(shd)


def _new_table(container, rows: int, cols: int, width_pt: float):
    """본문/셀은 add_table(rows, cols), 머리말/꼬리말은 폭도 함께 받는다."""
    try:
        return container.add_table(rows=rows, cols=cols)
    except TypeError:
        return container.add_table(rows, cols, Pt(width_pt))


def _set_cell_layout(cell, c) -> None:
    """칸 안쪽 여백과 세로 정렬. tcPr 안에서 tcBorders, shd 뒤에 와야 한다."""
    tcpr = cell._tc.get_or_add_tcPr()
    if c.margins:
        mar = OxmlElement("w:tcMar")
        for tag, v in zip(("top", "left", "bottom", "right"), (c.margins[2], c.margins[0], c.margins[3], c.margins[1])):
            el = OxmlElement(f"w:{tag}")
            el.set(qn("w:w"), str(int(round(v * 20))))
            el.set(qn("w:type"), "dxa")
            mar.append(el)
        tcpr.append(mar)
    va = OxmlElement("w:vAlign")
    va.set(qn("w:val"), {"top": "top", "bottom": "bottom"}.get(c.valign, "center"))
    tcpr.append(va)


def _add_table(container, t: Table, ctx: _Ctx) -> None:
    rows, cols = max(t.rows, 1), max(t.cols, 1)
    table = _new_table(container, rows, cols, sum(c.width or 0 for c in t.cells if c.row == 0) or 400)
    table.autofit = False
    if t.padding:  # 표 기본 안쪽 여백. 자기 여백이 있는 칸만 tcMar로 덮어쓴다.
        mar = OxmlElement("w:tblCellMar")
        for tag, v in zip(("top", "left", "bottom", "right"), (t.padding[2], t.padding[0], t.padding[3], t.padding[1])):
            el = OxmlElement(f"w:{tag}")
            el.set(qn("w:w"), str(int(round(v * 20))))
            el.set(qn("w:type"), "dxa")
            mar.append(el)
        table._tbl.tblPr.insert_element_before(mar, "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
    widths = _col_widths(t)
    for ci, w in widths.items():
        if ci < cols:
            table.columns[ci].width = Pt(w)
    row_h: dict[int, float] = {}
    for c in t.cells:
        if c.row >= rows or c.col >= cols:
            continue
        if c.rowspan == 1 and c.height:
            row_h[c.row] = max(row_h.get(c.row, 0), c.height)
        target = table.cell(c.row, c.col)
        er, ec = min(c.row + c.rowspan - 1, rows - 1), min(c.col + c.colspan - 1, cols - 1)
        if (er, ec) != (c.row, c.col):
            target = target.merge(table.cell(er, ec))
        if c.width:
            target.width = Pt(c.width)
        _set_cell_border(target, c.border)
        _set_cell_layout(target, c)
        first = True
        for b in c.blocks:
            if isinstance(b, Paragraph):
                if first:
                    _fill_paragraph(target.paragraphs[0], b, ctx)
                else:
                    _add_paragraph(target, b, ctx)
                first = False
            else:
                _add_table(target, b, ctx)
    for ri, h in row_h.items():
        row = table.rows[ri]
        row.height = Pt(h)
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST


def _setup_page(d, doc: Document) -> None:
    pg, sec = doc.page, d.sections[0]
    sec.page_width, sec.page_height = Pt(pg.width), Pt(pg.height)
    sec.orientation = WD_ORIENT.LANDSCAPE if pg.width > pg.height else WD_ORIENT.PORTRAIT
    sec.left_margin, sec.right_margin = Pt(pg.left), Pt(pg.right)
    # 한글: 본문은 (위쪽 여백 + 머리말 영역) 아래에서 시작한다. Word의 위쪽 여백은 본문 시작 위치다.
    sec.top_margin, sec.bottom_margin = Pt(pg.top + pg.header), Pt(pg.bottom + pg.footer)
    sec.header_distance, sec.footer_distance = Pt(pg.top), Pt(pg.bottom)


def _emit(container, blocks: list, ctx: _Ctx) -> None:
    """블록을 순서대로 쓴다. 한글의 '표를 품은 빈 문단'은 건너뛴다(Word는 표 앞 문단이 필요 없다).
    단, 표가 연달아 오면 Word가 하나로 합쳐 버리므로 사이의 문단은 남긴다."""
    prev_table = False
    for i, b in enumerate(blocks):
        if (isinstance(b, Paragraph) and b.hosts_table and not prev_table
                and i + 1 < len(blocks) and isinstance(blocks[i + 1], Table)):
            continue
        if isinstance(b, Paragraph):
            _add_paragraph(container, b, ctx)
        else:
            _add_table(container, b, ctx)
        prev_table = isinstance(b, Table)


def _fill_story(story, blocks: list, ctx: _Ctx) -> None:
    """머리말/꼬리말을 채운다. 머리말은 표로 끝나면 안 되므로 빈 문단을 끝에 남긴다."""
    story.is_linked_to_previous = False
    initial = story.paragraphs[0] if story.paragraphs else None
    _emit(story, blocks, ctx)
    if initial is None:
        return
    if isinstance(blocks[-1], Table):
        _mark_size(initial, 1)
        story._element.append(initial._element)  # 맨 뒤로 옮긴다
    elif not initial.text:
        initial._element.getparent().remove(initial._element)


def write_docx(doc: Document, path: Path, font: str | None = None) -> None:
    ctx = _Ctx(font)
    d = DocxDocument()
    _setup_page(d, doc)
    # 기본 문단 스타일의 간격이 서식을 덮지 않도록 0으로 둔다
    normal = d.styles["Normal"].paragraph_format
    normal.space_before = normal.space_after = Pt(0)
    blocks = list(doc.blocks)
    # 끝의 빈 문단은 눈에 보이는 내용이 없고, 조금만 넘쳐도 글자 없는 빈 쪽을 만든다
    while len(blocks) > 1 and isinstance(blocks[-1], Paragraph) and not blocks[-1].runs \
            and not blocks[-1].pictures and not blocks[-1].hosts_table:
        blocks.pop()
    _emit(d, blocks, ctx)
    if blocks and isinstance(blocks[-1], Table):
        d.add_paragraph()  # 본문은 문단으로 끝나야 한다
    if doc.header:
        _fill_story(d.sections[0].header, doc.header, ctx)
    if doc.footer:
        _fill_story(d.sections[0].footer, doc.footer, ctx)
    d.save(str(path))
