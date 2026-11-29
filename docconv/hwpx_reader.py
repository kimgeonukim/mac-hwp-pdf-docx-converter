"""HWPX(zip+XML) 리더. 문단·표·서식을 중간 모델로 읽는다."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from .pagenum import add_page_number
from .borders import HWPX_TO_STYLE, mm_to_pt
from .model import Border, Cell, Document, Page, Paragraph, Picture, Run, Side, Table

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH = "http://www.hancom.co.kr/hwpml/2011/head"
HC = "http://www.hancom.co.kr/hwpml/2011/core"
NS = {"hp": HP, "hh": HH, "hc": HC}

_ALIGN = {"JUSTIFY": "justify", "LEFT": "left", "RIGHT": "right", "CENTER": "center",
          "DISTRIBUTE": "justify", "DISTRIBUTE_SPACE": "justify"}
HWPUNIT_PT = 0.01


class HwpxError(RuntimeError):
    pass


def _q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


@dataclass
class _Char:
    scale: int
    spacing: int
    size: float
    bold: bool
    italic: bool
    underline: bool
    color: str | None
    font: str | None


@dataclass
class _Para:
    align: str
    line_spacing: float | None
    left: float
    indent: float
    before: float
    after: float


def _int(el, name: str, default: int = 0) -> int:
    v = el.get(name) if el is not None else None
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _side(el) -> Side | None:
    if el is None or el.get("type", "NONE") == "NONE":
        return None
    try:
        width = mm_to_pt(float((el.get("width") or "0.12 mm").split()[0]))
    except ValueError:
        width = 0.34
    color = (el.get("color") or "#000000").lstrip("#").upper()
    return Side(HWPX_TO_STYLE.get(el.get("type"), "solid"), width,
                None if color in ("000000", "NONE") or len(color) != 6 else color)


class _Styles:
    def __init__(self, header_xml: bytes):
        root = etree.fromstring(header_xml)
        self.borders: dict[int, Border | None] = {}
        for bf in root.iterfind(".//hh:borderFills/hh:borderFill", NS):
            brush = bf.find("hc:fillBrush/hc:winBrush", NS)
            if brush is None:  # 예전 버전이 hh로 쓴 파일도 읽는다
                brush = bf.find("hh:fillBrush/hc:winBrush", NS)
            fill = None
            if brush is not None:
                c = (brush.get("faceColor") or "none").lstrip("#").upper()
                if len(c) == 6 and c != "FFFFFF":
                    fill = c
            b = Border(_side(bf.find("hh:leftBorder", NS)), _side(bf.find("hh:rightBorder", NS)),
                       _side(bf.find("hh:topBorder", NS)), _side(bf.find("hh:bottomBorder", NS)), fill)
            self.borders[_int(bf, "id")] = b if (b.left or b.right or b.top or b.bottom or b.fill) else None
        self.fonts: dict[int, str] = {}
        for face in root.iterfind(".//hh:fontfaces/hh:fontface", NS):
            if face.get("lang") == "HANGUL":
                for f in face.iterfind("hh:font", NS):
                    self.fonts[_int(f, "id")] = f.get("face")
        self.chars: dict[int, _Char] = {}
        for cp in root.iterfind(".//hh:charProperties/hh:charPr", NS):
            color = (cp.get("textColor") or "#000000").lstrip("#").upper()
            ul = cp.find("hh:underline", NS)
            fr = cp.find("hh:fontRef", NS)
            rel = _int(cp.find("hh:relSz", NS), "hangul", 100) or 100
            self.chars[_int(cp, "id")] = _Char(
                scale=_int(cp.find("hh:ratio", NS), "hangul", 100) or 100,
                spacing=_int(cp.find("hh:spacing", NS), "hangul", 0),
                size=round(_int(cp, "height", 1000) / 100.0 * rel / 100.0, 2),
                bold=cp.find("hh:bold", NS) is not None,
                italic=cp.find("hh:italic", NS) is not None,
                underline=ul is not None and ul.get("type", "NONE") != "NONE",
                color=None if color in ("000000", "NONE") or len(color) != 6 else color,
                font=self.fonts.get(_int(fr, "hangul", -1)),
            )
        self.paras: dict[int, _Para] = {}
        for pp in root.iterfind(".//hh:paraProperties/hh:paraPr", NS):
            al = pp.find("hh:align", NS)
            # hp:switch 안의 case는 실제 HWPUNIT 값이다(default는 한글 바이너리 단위로 2배).
            scope = pp.find("hp:switch/hp:case", NS)
            if scope is None:
                scope = pp
            m = scope.find("hh:margin", NS)
            ls = scope.find("hh:lineSpacing", NS)

            def mv(tag: str) -> float:
                e = m.find(f"hc:{tag}", NS) if m is not None else None
                return _int(e, "value") * HWPUNIT_PT

            spacing = None
            if ls is not None and ls.get("type") == "PERCENT":
                spacing = _int(ls, "value", 160) / 100.0
            self.paras[_int(pp, "id")] = _Para(
                align=_ALIGN.get(al.get("horizontal", "JUSTIFY") if al is not None else "JUSTIFY", "left"),
                line_spacing=spacing,
                left=mv("left"), indent=mv("intent"), before=mv("prev"), after=mv("next"),
            )


def _page(root) -> Page | None:
    pp = root.find(".//hp:secPr/hp:pagePr", NS)
    if pp is None:
        return None
    mg = pp.find("hp:margin", NS)
    f = HWPUNIT_PT
    return Page(_int(pp, "width") * f, _int(pp, "height") * f, _int(mg, "left") * f,
                _int(mg, "right") * f, _int(mg, "top") * f, _int(mg, "bottom") * f,
                _int(mg, "header", 4252) * f, _int(mg, "footer", 4252) * f)


def _story(root, tag: str, reader) -> list:
    """첫 구역의 머리말/꼬리말(모든 쪽 적용분 우선) 본문."""
    found = list(root.iterfind(f".//hp:ctrl/hp:{tag}", NS))
    if not found:
        return []
    el = next((e for e in found if e.get("applyPageType", "BOTH") == "BOTH"), found[0])
    blocks: list = []
    for p in el.iterfind("hp:subList/hp:p", NS):
        reader.paragraph(p, blocks)
    return blocks


class _Reader:
    def __init__(self, styles: _Styles, load_bin=None):
        self.st = styles
        self._load_bin = load_bin or (lambda ref: None)
        self.pagenum: dict | None = None  # 첫 hp:pageNum 컨트롤(위치, 줄표 문자, 모양)

    def _picture(self, pic) -> Picture | None:
        img = pic.find("hc:img", NS)
        got = self._load_bin(img.get("binaryItemIDRef")) if img is not None else None
        if got is None:
            return None
        data, ext = got
        size = pic.find("hp:curSz", NS)
        if size is None or _int(size, "width") == 0:
            size = pic.find("hp:sz", NS)
        return Picture(data, ext, _int(size, "width") * HWPUNIT_PT, _int(size, "height") * HWPUNIT_PT)

    def _run_text(self, t) -> str:
        out = [t.text or ""]
        for ch in t:
            tag = etree.QName(ch).localname
            if tag == "lineBreak":
                out.append("\n")
            elif tag == "tab":
                out.append("\t")
            elif tag in ("nbSpace", "fwSpace"):
                out.append(" " if tag == "nbSpace" else "　")
            out.append(ch.tail or "")
        return "".join(out)

    def paragraph(self, p, sink: list) -> None:
        ps = self.st.paras.get(_int(p, "paraPrIDRef"))
        para = Paragraph(
            align=ps.align if ps else "left",
            line_spacing=ps.line_spacing if ps else None,
        )
        if ps:
            para.left_indent, para.first_indent = ps.left, ps.indent
            para.space_before, para.space_after = ps.before, ps.after
        tables: list[Table] = []
        first_char = None
        for run in p.iterfind("hp:run", NS):
            cs = self.st.chars.get(_int(run, "charPrIDRef"))
            if first_char is None:
                first_char = cs
            def mk(text: str, field: str | None = None) -> Run:
                if cs is None:
                    return Run(text, field=field)
                return Run(text, size=cs.size, bold=cs.bold, italic=cs.italic, underline=cs.underline,
                           color=cs.color, font=cs.font, scale=cs.scale, spacing=cs.spacing, field=field)

            # 글(hp:t)과 자동 쪽 번호(hp:ctrl/hp:autoNum)를 run 안의 순서대로 읽는다
            for child in run:
                tag = etree.QName(child).localname
                if tag == "t":
                    text = self._run_text(child)
                    if text:
                        para.runs.append(mk(text))
                elif tag == "ctrl":
                    for an in child.iterfind("hp:autoNum", NS):
                        nt = an.get("numType")
                        if nt in ("PAGE", "TOTAL_PAGE"):
                            para.runs.append(mk("", "page" if nt == "PAGE" else "pages"))
                    pn = child.find("hp:pageNum", NS)
                    if pn is not None and self.pagenum is None:
                        self.pagenum = dict(pn.attrib)
            for tbl in run.iterfind("hp:tbl", NS):
                tables.append(self.table(tbl))
            for pic in run.iterfind("hp:pic", NS):
                got = self._picture(pic)
                if got is not None:
                    para.pictures.append(got)
            for shape in run:
                if etree.QName(shape).localname in ("rect", "ellipse", "polygon", "curve", "arc"):
                    box = self._textbox(shape)
                    if box is not None:
                        tables.append(box)
        para.empty_size = first_char.size if first_char else None
        para.hosts_table = bool(tables) and not para.runs
        sink.append(para)
        sink.extend(tables)

    def _textbox(self, shape) -> Table | None:
        """글이 들어가는 도형(hp:drawText)을 테두리 있는 1칸짜리 표로 바꾼다. 글 없는 도형은 건너뛴다."""
        draw = shape.find("hp:drawText", NS)
        if draw is None:
            return None
        sz = shape.find("hp:sz", NS)
        cell = Cell(width=_int(sz, "width") * HWPUNIT_PT, height=_int(sz, "height") * HWPUNIT_PT, valign="top")
        ln = shape.find("hp:lineShape", NS)
        if ln is not None and ln.get("style", "SOLID") != "NONE":
            col = (ln.get("color") or "#000000").lstrip("#").upper()
            side = Side("solid", max(_int(ln, "width", 34) * HWPUNIT_PT, 0.25),
                        None if col in ("000000", "NONE") or len(col) != 6 else col)
        else:
            side = None
        brush = shape.find("hc:fillBrush/hc:winBrush", NS)
        fill = None
        if brush is not None:
            c = (brush.get("faceColor") or "none").lstrip("#").upper()
            fill = c if len(c) == 6 and c != "FFFFFF" else None
        if side or fill:
            cell.border = Border(side, side, side, side, fill)
        tm = draw.find("hp:textMargin", NS)
        if tm is not None:
            cell.margins = tuple(_int(tm, k) * HWPUNIT_PT for k in ("left", "right", "top", "bottom"))
        for p in draw.iterfind("hp:subList/hp:p", NS):
            self.paragraph(p, cell.blocks)
        return Table(rows=1, cols=1, cells=[cell], padding=cell.margins)

    def table(self, tbl) -> Table:
        t = Table(rows=_int(tbl, "rowCnt"), cols=_int(tbl, "colCnt"))
        im = tbl.find("hp:inMargin", NS)
        if im is not None:
            t.padding = tuple(_int(im, k) * HWPUNIT_PT for k in ("left", "right", "top", "bottom"))
        for tc in tbl.iterfind("hp:tr/hp:tc", NS):
            addr, span, sz = (tc.find(f"hp:{n}", NS) for n in ("cellAddr", "cellSpan", "cellSz"))
            cell = Cell(
                col=_int(addr, "colAddr"), row=_int(addr, "rowAddr"),
                colspan=_int(span, "colSpan", 1), rowspan=_int(span, "rowSpan", 1),
                width=_int(sz, "width") * HWPUNIT_PT, height=_int(sz, "height") * HWPUNIT_PT,
                border=self.st.borders.get(_int(tc, "borderFillIDRef", -1)),
            )
            sub = tc.find("hp:subList", NS)
            cell.valign = {"TOP": "top", "BOTTOM": "bottom"}.get(sub.get("vertAlign") if sub is not None else "", "center")
            cm = tc.find("hp:cellMargin", NS)
            if cm is not None and tc.get("hasMargin") == "1":
                cell.margins = tuple(_int(cm, k) * HWPUNIT_PT for k in ("left", "right", "top", "bottom"))
            for p in tc.iterfind("hp:subList/hp:p", NS):
                self.paragraph(p, cell.blocks)
            t.cells.append(cell)
        return t


_PN_POS = {"TOP_LEFT": "top-left", "TOP_CENTER": "top-center", "TOP_RIGHT": "top-right",
           "BOTTOM_LEFT": "bottom-left", "BOTTOM_CENTER": "bottom-center", "BOTTOM_RIGHT": "bottom-right",
           "OUTSIDE_TOP": "top-center", "INSIDE_TOP": "top-center"}


def _apply_pagenum(doc: Document, pn: dict | None) -> None:
    """본문에 놓인 쪽 번호 위치(hp:pageNum)를, 머리말/꼬리말에 쪽 번호 글이 이미 있지 않을 때만 반영한다."""
    if not pn or pn.get("pos", "NONE") == "NONE":
        return
    has_field = any(getattr(r, "field", None) for b in doc.header + doc.footer
                    if isinstance(b, Paragraph) for r in b.runs)
    if has_field:
        return
    add_page_number(doc, _PN_POS.get(pn.get("pos", ""), "bottom-center"), pn.get("sideChar", ""))


def read_hwpx(path: Path) -> Document:
    path = Path(path)
    if not zipfile.is_zipfile(path):
        raise HwpxError("HWPX(zip) 형식이 아닙니다")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "Contents/header.xml" not in names:
            raise HwpxError("Contents/header.xml이 없습니다")
        if any(n == "META-INF/manifest.xml" for n in names):
            m = z.read("META-INF/manifest.xml")
            if b"encryption" in m.lower():
                raise HwpxError("암호가 걸린 문서는 지원하지 않습니다")
        manifest: dict[str, str] = {}
        if "Contents/content.hpf" in names:
            for it in etree.fromstring(z.read("Contents/content.hpf")).iter("{http://www.idpf.org/2007/opf/}item"):
                manifest[it.get("id")] = it.get("href")

        def load_bin(ref):
            href = manifest.get(ref)
            if not href or href not in names:
                return None
            ext = href.rsplit(".", 1)[-1].lower()
            return z.read(href), ("jpg" if ext == "jpeg" else ext)

        reader = _Reader(_Styles(z.read("Contents/header.xml")), load_bin)
        secs = sorted((n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n)),
                      key=lambda n: int(re.findall(r"\d+", n)[-1]))
        if not secs:
            raise HwpxError("본문(section)이 없습니다")
        doc = Document()
        for i, n in enumerate(secs):
            root = etree.fromstring(z.read(n))
            if i == 0:
                doc.page = _page(root) or doc.page
                doc.header = _story(root, "header", reader)
                doc.footer = _story(root, "footer", reader)
            for p in root.iterfind("hp:p", NS):
                reader.paragraph(p, doc.blocks)
    _apply_pagenum(doc, reader.pagenum)
    return doc
