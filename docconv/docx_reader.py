"""DOCX 리더. 문단·표·서식을 중간 모델로 읽는다."""
from __future__ import annotations

from pathlib import Path

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from docx.text.run import Run as DocxRun

from .borders import DOCX_TO_STYLE
from .model import Border, Cell, Document, Page, Paragraph, Picture, Run, Side, Table

DEFAULT_SIZE = 10.0
_ALIGN = {
    WD_ALIGN_PARAGRAPH.CENTER: "center",
    WD_ALIGN_PARAGRAPH.RIGHT: "right",
    WD_ALIGN_PARAGRAPH.JUSTIFY: "justify",
    WD_ALIGN_PARAGRAPH.DISTRIBUTE: "justify",
}
TWIP_PT = 1 / 20
# Word의 '한 줄'(1.0) 줄 높이는 대략 글자 크기의 1.2배, 한글의 비율은 글자 크기 기준이다.
WORD_SINGLE_TO_HWP = 1.2


class _Defaults:
    """styles.xml의 docDefaults: 스타일에도 없는 값의 최종 기본값."""

    size: float = DEFAULT_SIZE
    space_before: float = 0.0
    space_after: float = 0.0
    line: float | None = None  # 배수


_DEF = _Defaults()  # read_docx가 문서마다 채운다


def _load_defaults(d) -> _Defaults:
    out = _Defaults()
    dd = d.styles.element.find(qn("w:docDefaults"))
    if dd is None:
        return out
    sz = dd.find(f".//{qn('w:sz')}")
    if sz is not None and sz.get(qn("w:val")):
        out.size = _num(sz.get(qn("w:val")), 20) / 2
    sp = dd.find(f".//{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:spacing')}")
    if sp is not None:
        out.space_before = _num(sp.get(qn("w:before"))) * TWIP_PT
        out.space_after = _num(sp.get(qn("w:after"))) * TWIP_PT
        if sp.get(qn("w:line")) and sp.get(qn("w:lineRule"), "auto") == "auto":
            out.line = _num(sp.get(qn("w:line"))) / 240
    return out


def _num(v, default: float = 0.0) -> float:
    """XML 속성 숫자. pdf2docx 같은 도구는 "4.0"처럼 소수 문자열을 쓰기도 한다."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _style_attr(style, getter):
    """문단/글자 스타일을 base_style까지 거슬러 올라가며 값을 찾는다."""
    while style is not None:
        v = getter(style)
        if v is not None:
            return v
        style = style.base_style
    return None


def _run_font(run, pstyle) -> Run:
    f = run.font
    size = f.size.pt if f.size else _style_attr(run.style, lambda s: s.font.size.pt if s.font.size else None)
    if size is None:
        size = _style_attr(pstyle, lambda s: s.font.size.pt if s.font.size else None)
    if size is None:
        size = _DEF.size
    bold = run.bold if run.bold is not None else _style_attr(pstyle, lambda s: s.font.bold)
    italic = run.italic if run.italic is not None else _style_attr(pstyle, lambda s: s.font.italic)
    ul = run.underline if run.underline is not None else _style_attr(pstyle, lambda s: s.font.underline)
    color = None
    rgb = f.color.rgb if f.color is not None and f.color.type is not None else None
    if rgb is None:
        rgb = _style_attr(pstyle, lambda s: s.font.color.rgb if s.font.color and s.font.color.type else None)
    if rgb is not None and str(rgb) not in ("000000",):
        color = str(rgb)
    name = f.name or _style_attr(pstyle, lambda s: s.font.name)
    east = None
    rpr = run._element.rPr
    if rpr is not None and rpr.rFonts is not None:
        east = rpr.rFonts.get(qn("w:eastAsia"))
    scale, spacing = 100, 0
    if rpr is not None:
        w_el, sp_el = rpr.find(qn("w:w")), rpr.find(qn("w:spacing"))
        if w_el is not None:
            scale = int(_num(w_el.get(qn("w:val")), 100)) or 100
        if sp_el is not None and size:
            spacing = int(round(_num(sp_el.get(qn("w:val"))) / 20 / size * 100))
    return Run(
        text="", scale=scale, spacing=spacing, size=size, bold=bool(bold), italic=bool(italic),
        underline=bool(ul), color=color, font=east or name,
    )


def _run_text(run) -> str:
    out = []
    for ch in run._element:
        tag = ch.tag.split("}")[1]
        if tag == "t":
            out.append(ch.text or "")
        elif tag == "tab":
            out.append("\t")
        elif tag in ("br", "cr"):
            if ch.get(qn("w:type")) not in ("page", "column"):
                out.append("\n")
    return "".join(out)


_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/bmp": "bmp"}
EMU_PT = 1 / 12700


def _pictures(run, part) -> list[Picture]:
    """run 안의 그림(inline/anchor 모두 글자처럼 취급)."""
    out = []
    for drawing in run._element.iter(qn("w:drawing")):
        blip = drawing.find(f".//{{{_A}}}blip")
        ext_el = drawing.find(f".//{{{_WP}}}extent")
        if blip is None or ext_el is None:
            continue
        rid = blip.get(qn("r:embed"))
        if not rid or rid not in part.related_parts:
            continue
        img = part.related_parts[rid]
        kind = _EXT.get(img.content_type)
        if kind is None:
            continue  # 지원하지 않는 형식(emf, svg 등)
        out.append(Picture(img.blob, kind, _num(ext_el.get("cx")) * EMU_PT, _num(ext_el.get("cy")) * EMU_PT))
    return out


def _field_kind(instr: str) -> str | None:
    word = (instr.split() or [""])[0].upper()
    return {"PAGE": "page", "NUMPAGES": "pages"}.get(word)


def _iter_items(p: DocxParagraph) -> list:
    """문단 안의 run을 순서대로 모은다. ('run', DocxRun) 또는 ('field', 종류, 서식용 DocxRun|None).
    p.runs는 하이퍼링크 안의 글을 건너뛰므로 직접 순회하고, PAGE/NUMPAGES 필드(단순/복합)를 찾는다.
    알 수 없는 필드는 결과 글(표시되는 글)을 일반 글자로 남긴다."""
    out: list = []
    state: dict | None = None

    def walk(parent) -> None:
        nonlocal state
        for child in parent.iterchildren():
            tag = child.tag
            if tag == qn("w:r"):
                run = DocxRun(child, p)
                fc = child.find(qn("w:fldChar"))
                if fc is not None:
                    kind = fc.get(qn("w:fldCharType"))
                    if kind == "begin":
                        state = {"instr": "", "fmt": run, "phase": "instr", "results": []}
                    elif kind == "separate" and state is not None:
                        state["phase"] = "result"
                    elif kind == "end" and state is not None:
                        fk = _field_kind(state["instr"])
                        if fk:
                            out.append(("field", fk, state["fmt"]))
                        else:
                            out.extend(("run", r) for r in state["results"])
                        state = None
                    continue
                if state is not None:
                    it = child.find(qn("w:instrText"))
                    if it is not None and state["phase"] == "instr":
                        state["instr"] += it.text or ""
                    elif state["phase"] == "result":
                        state["results"].append(run)
                    continue
                out.append(("run", run))
            elif tag == qn("w:fldSimple"):
                inner = [DocxRun(r, p) for r in child.iterchildren(qn("w:r"))]
                fk = _field_kind(child.get(qn("w:instr")) or "")
                if fk:
                    out.append(("field", fk, inner[0] if inner else None))
                else:
                    out.extend(("run", r) for r in inner)
            elif tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag"), qn("w:sdt"),
                         qn("w:sdtContent"), qn("w:customXml")):
                walk(child)

    walk(p._p)
    return out


_WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _textboxes(p: DocxParagraph) -> list[Table]:
    """문단 안의 글상자(wps:txbx)를 테두리 있는 1칸짜리 표로 바꾼다. mc:Fallback의 중복본은 건너뛴다."""
    out: list[Table] = []
    for tb in p._p.iter(f"{{{_WPS}}}txbx"):
        if any(a.tag == f"{{{_MC}}}Fallback" for a in tb.iterancestors()):
            continue
        content = tb.find(qn("w:txbxContent"))
        if content is None:
            continue
        wsp = next((a for a in tb.iterancestors() if a.tag == f"{{{_WPS}}}wsp"), None)
        drawing = next((a for a in tb.iterancestors() if a.tag == qn("w:drawing")), None)
        ext = drawing.find(f".//{{{_WP}}}extent") if drawing is not None else None
        cell = Cell(valign="top",
                    width=_num(ext.get("cx")) * EMU_PT if ext is not None else None,
                    height=_num(ext.get("cy")) * EMU_PT if ext is not None else None)
        side, fill = Side("solid", 0.75, None), None  # 워드 글상자의 기본: 검정 0.75pt 실선
        sp = wsp.find(f"{{{_WPS}}}spPr") if wsp is not None else None
        if sp is not None:
            ln = sp.find(f"{{{_A}}}ln")
            if ln is not None:
                if ln.find(f"{{{_A}}}noFill") is not None:
                    side = None
                else:
                    side = Side("solid", _num(ln.get("w"), 9525) * EMU_PT, None)
                    clr = ln.find(f"{{{_A}}}solidFill/{{{_A}}}srgbClr")
                    if clr is not None and (clr.get("val") or "").upper() != "000000":
                        side = Side("solid", side.width, (clr.get("val") or "").upper())
            fc = sp.find(f"{{{_A}}}solidFill/{{{_A}}}srgbClr")
            if fc is not None and (fc.get("val") or "").upper() not in ("FFFFFF", ""):
                fill = fc.get("val").upper()
        if side or fill:
            cell.border = Border(side, side, side, side, fill)
        body = wsp.find(f"{{{_WPS}}}bodyPr") if wsp is not None else None
        if body is not None:
            cell.margins = tuple(_num(body.get(k), d) * EMU_PT for k, d in
                                 (("lIns", 91440), ("rIns", 91440), ("tIns", 45720), ("bIns", 45720)))
        for child in content.iterchildren():
            if child.tag == qn("w:p"):
                cell.blocks.append(_paragraph(DocxParagraph(child, p)))
            elif child.tag == qn("w:tbl"):
                cell.blocks.append(_table(DocxTable(child, p)))
        out.append(Table(rows=1, cols=1, cells=[cell]))
    return out


def _para_blocks(p: DocxParagraph) -> list:
    """문단 + 그 안의 글상자(표). 글 없이 글상자만 있으면 '표를 품은 문단'으로 표시한다."""
    para = _paragraph(p)
    boxes = _textboxes(p)
    if boxes and not para.runs and not para.pictures:
        para.hosts_table = True
    return [para] + boxes


def _paragraph(p: DocxParagraph) -> Paragraph:
    pf = p.paragraph_format
    style = p.style
    align = p.alignment if p.alignment is not None else _style_attr(style, lambda s: s.paragraph_format.alignment)
    para = Paragraph(align=_ALIGN.get(align, "left"))

    # 줄 간격: 배수는 한글 비율로, 정확/최소(pt)는 글자 크기 대비 비율로 환산
    ls = pf.line_spacing if pf.line_spacing is not None else _style_attr(style, lambda s: s.paragraph_format.line_spacing)
    sizes = []
    for item in _iter_items(p):
        if item[0] == "field":
            _kind, name, fmt = item
            m = _run_font(fmt, style) if fmt is not None else Run(size=_DEF.size)
            m.text, m.field = "", name
            para.runs.append(m)
            sizes.append(m.size)
            continue
        r = item[1]
        para.pictures.extend(_pictures(r, p.part))
        m = _run_font(r, style)
        m.text = _run_text(r)
        if m.text:
            # 같은 서식이 이어지면 합친다(필드 run과는 합치지 않는다)
            if para.runs and not para.runs[-1].field and _same_fmt(para.runs[-1], m):
                para.runs[-1].text += m.text
            else:
                para.runs.append(m)
            sizes.append(m.size)
    base = max(sizes) if sizes else (
        _style_attr(style, lambda s: s.font.size.pt if s.font.size else None) or _DEF.size)
    para.empty_size = base
    if ls is None:
        para.line_spacing = (_DEF.line or 1.0) * WORD_SINGLE_TO_HWP
    elif isinstance(ls, float):
        para.line_spacing = ls * WORD_SINGLE_TO_HWP
    else:  # Length(EMU)
        rule = pf.line_spacing_rule
        para.line_spacing = max(ls.pt / base, 1.0)
        if rule == WD_LINE_SPACING.AT_LEAST:
            para.line_spacing = max(para.line_spacing, WORD_SINGLE_TO_HWP)

    def length(v, getter, default=0.0):
        if v is not None:
            return v.pt
        s = _style_attr(style, getter)
        return s.pt if s is not None else default

    left = length(pf.left_indent, lambda s: s.paragraph_format.left_indent)
    first = length(pf.first_line_indent, lambda s: s.paragraph_format.first_line_indent)
    para.space_before = length(pf.space_before, lambda s: s.paragraph_format.space_before, _DEF.space_before)
    para.space_after = length(pf.space_after, lambda s: s.paragraph_format.space_after, _DEF.space_after)
    # 모델은 한글식: left는 첫 줄 위치, 내어쓰기면 나머지 줄은 left+|indent|
    if first < 0:
        para.left_indent, para.first_indent = left + first, first
    else:
        para.left_indent, para.first_indent = left, first
    return para


def _same_fmt(a: Run, b: Run) -> bool:
    return (a.size, a.bold, a.italic, a.underline, a.color, a.font) == (
        b.size, b.bold, b.italic, b.underline, b.color, b.font)


def _grid_widths(tbl: DocxTable) -> list[float]:
    grid = tbl._tbl.tblGrid
    return [_num(g.get(qn("w:w"))) * TWIP_PT for g in grid.findall(qn("w:gridCol"))] if grid is not None else []


def _side_from(el) -> Side | None | bool:
    """w:top 같은 테두리 요소 -> Side, 선 없음 -> None, 요소 없음 -> False(상위 설정을 따름)."""
    if el is None:
        return False
    val = el.get(qn("w:val"))
    if val in (None, "nil", "none"):
        return None
    sz = el.get(qn("w:sz"))
    color = (el.get(qn("w:color")) or "auto").upper()
    return Side(DOCX_TO_STYLE.get(val, "solid"), (float(sz) / 8 if sz else 0.5),
                None if color in ("AUTO", "000000") else color)


def _border_set(borders_el) -> dict:
    out = {}
    if borders_el is not None:
        for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
            out[name] = _side_from(borders_el.find(qn(f"w:{name}")))
    return out


def _table_borders(tbl: DocxTable) -> dict:
    """표 스타일 < 표 자체 설정 순으로 합친 표 테두리."""
    merged: dict = {}
    style = tbl.style
    chain = []
    while style is not None:
        chain.append(style)
        style = style.base_style
    for st in reversed(chain):
        ppr = st.element.find(qn("w:tblPr"))
        if ppr is not None:
            merged.update({k: v for k, v in _border_set(ppr.find(qn("w:tblBorders"))).items() if v is not False})
    ppr = tbl._tbl.tblPr
    if ppr is not None:
        merged.update({k: v for k, v in _border_set(ppr.find(qn("w:tblBorders"))).items() if v is not False})
    return merged


def _resolve_borders(t: Table, tblb: dict, own: dict[int, dict]) -> None:
    """셀 위치(바깥/안쪽)에 맞춰 표 테두리와 셀 테두리를 합쳐 Cell.border를 정한다."""
    for idx, c in enumerate(t.cells):
        edges = {
            "top": "top" if c.row == 0 else "insideH",
            "bottom": "bottom" if c.row + c.rowspan >= t.rows else "insideH",
            "left": "left" if c.col == 0 else "insideV",
            "right": "right" if c.col + c.colspan >= t.cols else "insideV",
        }
        sides = {}
        for side, tbl_key in edges.items():
            v = tblb.get(tbl_key)
            cell_v = own.get(idx, {}).get(side, False)
            sides[side] = cell_v if cell_v is not False else v
        fill = own.get(idx, {}).get("fill")
        if any(sides.values()) or fill:
            c.border = Border(sides["left"], sides["right"], sides["top"], sides["bottom"], fill)


def _table_padding(tbl: DocxTable) -> tuple[float, float, float, float]:
    """표 기본 안쪽 여백(좌,우,상,하 pt): 표 자체 설정 > 표 스타일 > Word 기본(좌우 5.4pt)."""
    sources = [tbl._tbl.tblPr]
    style = tbl.style
    while style is not None:
        sources.append(style.element.find(qn("w:tblPr")))
        style = style.base_style
    for ppr in sources:
        mar = ppr.find(qn("w:tblCellMar")) if ppr is not None else None
        if mar is not None:
            def mv(name):
                e = mar.find(qn(f"w:{name}"))
                return _num(e.get(qn("w:w"))) / 20 if e is not None else 0.0
            return (mv("left"), mv("right"), mv("top"), mv("bottom"))
    return (5.4, 5.4, 0.0, 0.0)


def _table(tbl: DocxTable) -> Table:
    widths = _grid_widths(tbl)
    rows = tbl._tbl.tr_lst
    t = Table(rows=len(rows), cols=len(widths) or max((len(r.tc_lst) for r in rows), default=1))
    # 세로 병합 계산을 위해 (행, 열) -> 셀 객체를 기억한다
    open_v: dict[int, Cell] = {}
    own: dict[int, dict] = {}  # 셀 인덱스 -> 셀 자체의 테두리/배경 설정
    for ri, tr in enumerate(rows):
        col = 0
        for tc in tr.tc_lst:
            pr = tc.tcPr
            gs = pr.find(qn("w:gridSpan")) if pr is not None else None
            span = int(_num(gs.get(qn("w:val")), 1)) if gs is not None else 1
            vmel = pr.find(qn("w:vMerge")) if pr is not None else None
            vm = (vmel.get(qn("w:val")) or "continue") if vmel is not None else None
            if vm == "continue":
                if col in open_v:
                    open_v[col].rowspan += 1
                col += span
                continue
            cell = Cell(row=ri, col=col, colspan=span, valign="top")  # Word 기본은 위쪽
            cell.width = sum(widths[col : col + span]) if widths else None
            from docx.table import _Cell

            c = _Cell(tc, tbl)
            for child in tc.iterchildren():
                if child.tag == qn("w:p"):
                    cell.blocks.extend(_para_blocks(DocxParagraph(child, c)))
                elif child.tag == qn("w:tbl"):
                    cell.blocks.append(_table(DocxTable(child, c)))
            if pr is not None:
                va = pr.find(qn("w:vAlign"))
                cell.valign = {"top": "top", "bottom": "bottom"}.get(va.get(qn("w:val")) if va is not None else "", "top")
                mar = pr.find(qn("w:tcMar"))
                if mar is not None:
                    def mv(name):
                        e = mar.find(qn(f"w:{name}"))
                        return _num(e.get(qn("w:w"))) / 20 if e is not None else 0.0
                    cell.margins = (mv("left"), mv("right"), mv("top"), mv("bottom"))
                own[len(t.cells)] = {k: v for k, v in _border_set(pr.find(qn("w:tcBorders"))).items()
                                     if k in ("top", "left", "bottom", "right")}
                shd = pr.find(qn("w:shd"))
                fill = (shd.get(qn("w:fill")) or "auto").upper() if shd is not None else "AUTO"
                own[len(t.cells)]["fill"] = None if fill in ("AUTO", "FFFFFF") or len(fill) != 6 else fill
            t.cells.append(cell)
            if vm == "restart":
                open_v[col] = cell
            else:
                open_v.pop(col, None)
            col += span
        # 행 높이
        trh = tr.trPr.trHeight_val if tr.trPr is not None and tr.trPr.trHeight_val is not None else None
        if trh is not None:
            for c in t.cells:
                if c.row == ri and c.rowspan == 1:
                    c.height = trh.pt
    _resolve_borders(t, _table_borders(tbl), own)
    t.padding = _table_padding(tbl)
    return t


def _story_blocks(story) -> list:
    """머리말/꼬리말 본문. 자기 내용이 없거나 빈 문단뿐이면 빈 목록."""
    if story.is_linked_to_previous:
        return []
    out: list = []
    for child in story._element.iterchildren():
        if child.tag == qn("w:p"):
            out.extend(_para_blocks(DocxParagraph(child, story)))
        elif child.tag == qn("w:tbl"):
            out.append(_table(DocxTable(child, story)))
    if all(isinstance(b, Paragraph) and not b.text.strip() and not b.pictures and not any(r.field for r in b.runs)
           for b in out):
        return []
    return out


def read_docx(path: Path) -> Document:
    global _DEF
    d = DocxDocument(str(path))
    _DEF = _load_defaults(d)
    doc = Document()
    sec = d.sections[0]
    hd = sec.header_distance.pt if sec.header_distance is not None else 36.0
    fd = sec.footer_distance.pt if sec.footer_distance is not None else 36.0
    # Word의 위/아래 여백은 본문 시작 위치. 한글식으로 (머리말 거리 + 머리말 영역)으로 나눈다.
    doc.page = Page(
        width=sec.page_width.pt, height=sec.page_height.pt,
        left=sec.left_margin.pt, right=sec.right_margin.pt,
        top=hd, bottom=fd,
        header=max(sec.top_margin.pt - hd, 0.0), footer=max(sec.bottom_margin.pt - fd, 0.0),
    )
    doc.header = _story_blocks(sec.header)
    doc.footer = _story_blocks(sec.footer)
    for child in d.element.body.iterchildren():
        if child.tag == qn("w:p"):
            doc.blocks.extend(_para_blocks(DocxParagraph(child, d)))
        elif child.tag == qn("w:tbl"):
            doc.blocks.append(_table(DocxTable(child, d)))
    return doc
