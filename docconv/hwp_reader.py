"""HWP 5.x(OLE 바이너리) 리더. 문단·표·글자/문단 서식을 중간 모델로 읽는다."""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

import olefile

from .pagenum import add_page_number
from .model import Border, Cell, Document, Page, Paragraph, Picture, Run, Side, Table

TAG_ID_MAPPINGS = 0x11
TAG_BIN_DATA = 0x12
TAG_FACE_NAME = 0x13
TAG_BORDER_FILL = 0x14
TAG_CHAR_SHAPE = 0x15
TAG_PARA_SHAPE = 0x19
TAG_PARA_HEADER = 0x42
TAG_PARA_TEXT = 0x43
TAG_PARA_CHAR_SHAPE = 0x44
TAG_CTRL_HEADER = 0x47
TAG_LIST_HEADER = 0x48
TAG_SHAPE_COMPONENT = 0x4C
TAG_PAGE_DEF = 0x49
TAG_SHAPE_PICTURE = 0x55
TAG_TABLE = 0x4D

HWPUNIT_PT = 0.01  # 1 HWPUNIT = 1/7200 inch = 0.01 pt

# 텍스트 안의 제어 문자 중 16바이트(8 WCHAR)를 차지하는 것(인라인/확장 컨트롤)
_WIDE_CTRL = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}
# 한글 테두리 굵기 번호 -> mm
_WIDTH_MM = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
_LINE_STYLE = {1: "solid", 2: "dash", 3: "dot", 4: "dashdot", 5: "dashdot", 6: "dash", 7: "dot",
               8: "double", 9: "double", 10: "double", 11: "double"}
_ALIGN = {0: "justify", 1: "left", 2: "right", 3: "center", 4: "justify", 5: "left"}


class HwpError(RuntimeError):
    pass


class _Rec:
    __slots__ = ("tag", "level", "data", "children")

    def __init__(self, tag: int, level: int, data: bytes):
        self.tag, self.level, self.data, self.children = tag, level, data, []


@dataclass
class _CharShape:
    scale: int
    spacing: int
    size: float
    bold: bool
    italic: bool
    underline: bool
    color: str | None
    font: str | None


@dataclass
class _ParaShape:
    align: str
    line_spacing: float | None
    left: float = 0.0
    indent: float = 0.0
    before: float = 0.0
    after: float = 0.0


def _records(buf: bytes) -> list[_Rec]:
    out, pos = [], 0
    while pos + 4 <= len(buf):
        (h,) = struct.unpack_from("<I", buf, pos)
        pos += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            (size,) = struct.unpack_from("<I", buf, pos)
            pos += 4
        out.append(_Rec(tag, level, buf[pos : pos + size]))
        pos += size
    return out


def _tree(recs: list[_Rec]) -> list[_Rec]:
    roots: list[_Rec] = []
    stack: list[_Rec] = []
    for r in recs:
        while stack and stack[-1].level >= r.level:
            stack.pop()
        (stack[-1].children if stack else roots).append(r)
        stack.append(r)
    return roots


class _Styles:
    """DocInfo의 글꼴/글자 모양/문단 모양 표."""

    def __init__(self, docinfo: bytes):
        self.bin_ext: dict[int, str] = {}  # BinData 번호 -> 확장자
        self.borders: list[Border | None] = []
        self.char_shapes: list[_CharShape] = []
        self.para_shapes: list[_ParaShape] = []
        faces: list[str] = []
        n_hangul = 0
        raw_char: list[bytes] = []
        for r in _records(docinfo):
            if r.tag == TAG_ID_MAPPINGS and len(r.data) >= 8:
                n_hangul = struct.unpack_from("<I", r.data, 4)[0]
            elif r.tag == TAG_FACE_NAME:
                (n,) = struct.unpack_from("<H", r.data, 1)
                faces.append(r.data[3 : 3 + n * 2].decode("utf-16-le", "replace"))
            elif r.tag == TAG_BIN_DATA and len(r.data) >= 8 and (struct.unpack_from("<H", r.data, 0)[0] & 0xF) == 1:
                bid, n = struct.unpack_from("<HH", r.data, 2)
                self.bin_ext[bid] = r.data[6 : 6 + n * 2].decode("utf-16-le", "replace").lower()
            elif r.tag == TAG_BORDER_FILL:
                self.borders.append(self._border(r.data))
            elif r.tag == TAG_CHAR_SHAPE:
                raw_char.append(r.data)
            elif r.tag == TAG_PARA_SHAPE:
                self.para_shapes.append(self._para_shape(r.data))
        hangul = faces[:n_hangul] if n_hangul else faces
        for d in raw_char:
            self.char_shapes.append(self._char_shape(d, hangul))

    @staticmethod
    def _border(d: bytes) -> Border | None:
        """BORDER_FILL: 속성(2) + 4변(종류1,굵기1,색4)x4 + 대각선(6) + 채움(종류4, 배경색4, ...)."""

        def side(i: int) -> Side | None:
            kind, width, color = struct.unpack_from("<BBI", d, 2 + 6 * i)
            if kind == 0:
                return None
            r, g, b = color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF
            return Side(_LINE_STYLE.get(kind, "solid"), _WIDTH_MM[min(width, 15)] * 72 / 25.4,
                        None if (r, g, b) == (0, 0, 0) else f"{r:02X}{g:02X}{b:02X}")

        fill = None
        if len(d) >= 40:
            (ftype,) = struct.unpack_from("<I", d, 32)
            if ftype & 1:
                (c,) = struct.unpack_from("<I", d, 36)
                r, g, b = c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF
                if (r, g, b) != (255, 255, 255):
                    fill = f"{r:02X}{g:02X}{b:02X}"
        left, right, top, bottom = side(0), side(1), side(2), side(3)
        if not (left or right or top or bottom or fill):
            return None
        return Border(left, right, top, bottom, fill)

    @staticmethod
    def _char_shape(d: bytes, hangul: list[str]) -> _CharShape:
        face_id = struct.unpack_from("<H", d, 0)[0]
        height, attr = struct.unpack_from("<iI", d, 42)
        (color,) = struct.unpack_from("<I", d, 52)
        r, g, b = color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF
        hexcolor = None if (r, g, b) == (0, 0, 0) else f"{r:02X}{g:02X}{b:02X}"
        font = hangul[face_id] if face_id < len(hangul) else None
        rel = d[28] or 100  # 상대 크기(%): 실제 글자 크기에 곱한다
        return _CharShape(
            scale=d[14] or 100,
            spacing=struct.unpack_from("b", d, 21)[0],
            size=round(height / 100.0 * rel / 100.0, 2),
            italic=bool(attr & 1),
            bold=bool(attr & 2),
            underline=((attr >> 2) & 3) in (1, 3),
            color=hexcolor,
            font=font,
        )

    @staticmethod
    def _para_shape(d: bytes) -> _ParaShape:
        (attr1,) = struct.unpack_from("<I", d, 0)
        align = _ALIGN.get((attr1 >> 2) & 7, "left")
        ls_type = attr1 & 3  # 0: 비율, 1: 고정, 2: 여백만, 3: 최소
        left, _right, indent, before, after, old_ls = struct.unpack_from("<6i", d, 4)
        spacing = None
        if ls_type == 0:
            # 5.0.2.5 이상은 offset 52에 새 값이 있을 수 있고, 없으면 offset 24 값을 쓴다
            new_ls = struct.unpack_from("<I", d, 52)[0] if len(d) >= 56 else 0
            val = new_ls or old_ls
            if 50 <= val <= 500:
                spacing = val / 100.0
        k = 0.005  # 여백·간격 값은 HWPUNIT의 2배 단위
        return _ParaShape(align=align, line_spacing=spacing, left=left * k,
                          indent=indent * k, before=before * k, after=after * k)


def _chars(data: bytes) -> list[tuple[int, str]]:
    """(WCHAR 위치, 문자) 목록. 문단 끝(13)과 제어 문자는 제외하되 위치는 계속 센다."""
    out, i, pos, n = [], 0, 0, len(data)
    while i + 2 <= n:
        (c,) = struct.unpack_from("<H", data, i)
        if c in _WIDE_CTRL:
            if c == 9:
                out.append((pos, "\t"))
            i += 16
            pos += 8
        elif c == 10:
            out.append((pos, "\n"))
            i += 2
            pos += 1
        elif c < 32:
            i += 2
            pos += 1
        else:
            out.append((pos, chr(c)))
            i += 2
            pos += 1
    return out


_MAGIC = ((b"\x89PNG", "png"), (b"\xff\xd8", "jpg"), (b"GIF8", "gif"), (b"BM", "bmp"))


def _sniff(data: bytes) -> str | None:
    for magic, ext in _MAGIC:
        if data.startswith(magic):
            return ext
    return None


class _Reader:
    def __init__(self, styles: _Styles, load_bin=None):
        self.st = styles
        self._load_bin = load_bin or (lambda bid: None)
        self.header: list | None = None  # 첫 구역의 머리말/꼬리말 (모든 쪽 적용분 우선)
        self.footer: list | None = None
        self._hf_both = {"header": False, "footer": False}
        self.pagenum: bytes | None = None  # 쪽 번호 위치 컨트롤(pgnp) 데이터

    def _story(self, ctrl: _Rec, kind: str) -> None:
        """머리말(head)/꼬리말(foot) 컨트롤. 적용 쪽: 0 양쪽, 1 짝수, 2 홀수."""
        apply = struct.unpack_from("<I", ctrl.data, 4)[0] & 3 if len(ctrl.data) >= 8 else 0
        blocks: list = []
        for c in ctrl.children:
            if c.tag == TAG_PARA_HEADER:
                self.paragraph(c, blocks)
        if apply == 0:
            # 같은 자리에 모든 쪽 적용 머리말이 여러 개면(글자 머리말 + 로고 머리말 등) 모두 보여 준다
            if self._hf_both[kind]:
                getattr(self, kind).extend(blocks)
            else:
                setattr(self, kind, blocks)
                self._hf_both[kind] = True
        elif getattr(self, kind) is None:
            setattr(self, kind, blocks)  # 짝수/홀수 전용만 있으면 그것이라도 쓴다

    def _textbox(self, ctrl: _Rec) -> Table | None:
        """글이 들어가는 그리기 개체(글상자)를 테두리 있는 1칸짜리 표로 바꾼다.
        선·채움 정보는 해석하지 않고 얇은 검정 실선으로 근사한다. 글이 없는 장식 도형은 건너뛴다."""
        comp = next((c for c in ctrl.children if c.tag == TAG_SHAPE_COMPONENT), None)
        if comp is None or len(ctrl.data) < 24:
            return None
        lh = next((c for c in comp.children if c.tag == TAG_LIST_HEADER), None)
        if lh is None:
            return None
        w, h = struct.unpack_from("<II", ctrl.data, 16)
        cell = Cell(width=w * HWPUNIT_PT, height=h * HWPUNIT_PT, valign="top",
                    border=Border(*(Side("solid", 0.34, None),) * 4))
        if len(lh.data) >= 16:  # 글상자 안 여백(좌,우,상,하)
            cell.margins = tuple(v * HWPUNIT_PT for v in struct.unpack_from("<4H", lh.data, 8))
        for c in comp.children:
            if c.tag == TAG_PARA_HEADER:
                self.paragraph(c, cell.blocks)
        return Table(rows=1, cols=1, cells=[cell], padding=cell.margins)

    def _picture(self, ctrl: _Rec) -> Picture | None:
        """gso(그리기 개체) 컨트롤 안의 그림 레코드를 찾아 Picture로 만든다. 그림이 아니면 None."""
        stack = list(ctrl.children)
        pic = None
        while stack:
            n = stack.pop()
            if n.tag == TAG_SHAPE_PICTURE and len(n.data) >= 73:
                pic = n
                break
            stack.extend(n.children)
        if pic is None or len(ctrl.data) < 24:
            return None
        (bid,) = struct.unpack_from("<H", pic.data, 71)
        got = self._load_bin(bid)
        if got is None:
            return None
        w, h = struct.unpack_from("<II", ctrl.data, 16)
        return Picture(got[0], got[1], w * HWPUNIT_PT, h * HWPUNIT_PT)

    def _shape(self, idx: int) -> _CharShape | None:
        return self.st.char_shapes[idx] if 0 <= idx < len(self.st.char_shapes) else None

    def paragraph(self, node: _Rec, sink: list) -> None:
        pshape_id = struct.unpack_from("<H", node.data, 8)[0] if len(node.data) >= 10 else 0
        ps = self.st.para_shapes[pshape_id] if pshape_id < len(self.st.para_shapes) else None
        chars: list[tuple[int, str]] = []
        cs_pairs: list[tuple[int, int]] = []
        tables: list[Table] = []
        pics: list[Picture] = []
        for ch in node.children:
            if ch.tag == TAG_PARA_TEXT:
                chars = _chars(ch.data)
            elif ch.tag == TAG_PARA_CHAR_SHAPE:
                cs_pairs = [struct.unpack_from("<II", ch.data, o) for o in range(0, len(ch.data) - 7, 8)]
            elif ch.tag == TAG_CTRL_HEADER and ch.data[:4] == b" lbt":
                tables.append(self.table(ch))
            elif ch.tag == TAG_CTRL_HEADER and ch.data[:4] in (b"daeh", b"toof"):
                self._story(ch, "header" if ch.data[:4] == b"daeh" else "footer")
            elif ch.tag == TAG_CTRL_HEADER and ch.data[:4] == b" osg":
                pic = self._picture(ch)
                if pic is not None:
                    pics.append(pic)
                else:
                    box = self._textbox(ch)
                    if box is not None:
                        tables.append(box)
            elif ch.tag == TAG_CTRL_HEADER and ch.data[:4] == b"pngp":  # 파일에는 id가 거꾸로("pgnp" -> pngp) 저장된다
                self.pagenum = ch.data

        para = Paragraph(align=ps.align if ps else "left", line_spacing=ps.line_spacing if ps else None)
        para.pictures = pics
        if ps:
            para.left_indent, para.first_indent = ps.left, ps.indent
            para.space_before, para.space_after = ps.before, ps.after
        first = self._shape(cs_pairs[0][1]) if cs_pairs else None
        para.empty_size = first.size if first else None

        # 글자 모양이 바뀌는 지점마다 run을 나눈다
        cur_key, buf = None, []

        def flush():
            if buf:
                para.runs.append(self._run("".join(buf), cur_key))
                buf.clear()

        for pos, ch_ in chars:
            sid = 0
            for p, s in cs_pairs:
                if p <= pos:
                    sid = s
                else:
                    break
            if sid != cur_key:
                flush()
                cur_key = sid
            buf.append(ch_)
        flush()
        para.hosts_table = bool(tables) and not para.runs
        sink.append(para)
        sink.extend(tables)

    def _run(self, text: str, sid: int | None) -> Run:
        cs = self._shape(sid) if sid is not None else None
        if cs is None:
            return Run(text)
        return Run(text, size=cs.size, bold=cs.bold, italic=cs.italic,
                   underline=cs.underline, color=cs.color, font=cs.font,
                   scale=cs.scale, spacing=cs.spacing)

    def table(self, ctrl: _Rec) -> Table:
        t = Table()
        cell: Cell | None = None
        for ch in ctrl.children:
            if ch.tag == TAG_TABLE:
                _, t.rows, t.cols = struct.unpack_from("<IHH", ch.data, 0)
                if len(ch.data) >= 18:
                    t.padding = tuple(v * HWPUNIT_PT for v in struct.unpack_from("<4H", ch.data, 10))
            elif ch.tag == TAG_LIST_HEADER:
                col, row, cs, rs, w, h = struct.unpack_from("<HHHHII", ch.data, 8)
                cell = Cell(col=col, row=row, colspan=cs, rowspan=rs,
                            width=w * HWPUNIT_PT, height=h * HWPUNIT_PT)
                (lattr,) = struct.unpack_from("<I", ch.data, 4)  # 문단 리스트 속성: 5-6비트가 세로 정렬
                cell.valign = {0: "top", 1: "center", 2: "bottom"}.get((lattr >> 5) & 3, "center")
                # 칸 여백은 '안 여백 지정'(bit16)이 켜진 칸만 쓴다. 꺼진 칸은 표 기본 여백이 적용되고,
                # 이때 칸에 저장된 값은 쓰이지 않는다(그 값을 쓰면 안쪽 폭이 줄어 글이 꺾인다).
                if (lattr >> 16) & 1:
                    cell.margins = tuple(v * HWPUNIT_PT for v in struct.unpack_from("<4H", ch.data, 24))
                if len(ch.data) >= 34:  # 테두리/배경 번호(1부터)
                    (bf,) = struct.unpack_from("<H", ch.data, 32)
                    if 1 <= bf <= len(self.st.borders):
                        cell.border = self.st.borders[bf - 1]
                t.cells.append(cell)
            elif ch.tag == TAG_PARA_HEADER and cell is not None:
                self.paragraph(ch, cell.blocks)
        return t


def _find_page(nodes: list[_Rec]) -> Page | None:
    """구역 정의(secd) 컨트롤 안의 PAGE_DEF에서 용지 크기와 여백을 읽는다."""

    def visit(n: _Rec):
        if n.tag == TAG_CTRL_HEADER and n.data[:4] == b"dces":
            for c in n.children:
                if c.tag == TAG_PAGE_DEF:
                    w, h, l, r, t, b, hd, ft = struct.unpack_from("<8I", c.data, 0)
                    (attr,) = struct.unpack_from("<I", c.data, 36)
                    if attr & 1:  # 가로 방향
                        w, h = h, w
                    f = HWPUNIT_PT
                    return Page(w * f, h * f, l * f, r * f, t * f, b * f, hd * f, ft * f)
        for c in n.children:
            got = visit(c)
            if got:
                return got
        return None

    for n in nodes:
        got = visit(n)
        if got:
            return got
    return None


def _apply_page_number(doc: Document, data: bytes | None) -> None:
    """'쪽 번호 위치'(pngp) 컨트롤. attr 8~11비트가 위치(1~3 위쪽 좌/중/우, 4~6 아래쪽 좌/중/우),
    뒤에 사용자 기호, 앞/뒤 장식, 줄표 문자(각 u16)."""
    if not data or len(data) < 16:
        return
    (attr,) = struct.unpack_from("<I", data, 4)
    pos = (attr >> 8) & 0xF
    if pos == 0:
        return  # 쪽 번호 없음
    _user, prefix, suffix, dash = struct.unpack_from("<4H", data, 8)
    name = {1: "top-left", 2: "top-center", 3: "top-right", 4: "bottom-left", 5: "bottom-center",
            6: "bottom-right"}.get(pos, "top-center" if pos in (7, 9) else "bottom-center")
    add_page_number(doc, name, chr(dash) if dash else "", chr(prefix) if prefix else "",
                    chr(suffix) if suffix else "")


def read_hwp(path: Path) -> Document:
    path = Path(path)
    if not olefile.isOleFile(str(path)):
        raise HwpError("HWP 5.x 형식이 아닙니다 (HWPX는 별도 리더 사용)")
    ole = olefile.OleFileIO(str(path))
    header = ole.openstream("FileHeader").read()
    if not header.startswith(b"HWP Document File"):
        raise HwpError("HWP 파일 헤더가 올바르지 않습니다")
    (flags,) = struct.unpack_from("<I", header, 36)
    compressed, encrypted = bool(flags & 1), bool(flags & 2)
    if encrypted:
        raise HwpError("암호가 걸린 문서는 지원하지 않습니다")

    def load(name: str) -> bytes:
        raw = ole.openstream(name).read()
        return zlib.decompress(raw, -15) if compressed else raw

    styles = _Styles(load("DocInfo"))

    def load_bin(bid: int):
        ext = styles.bin_ext.get(bid)
        name = f"BinData/BIN{bid:04X}.{ext}" if ext else None
        if not name or not ole.exists(name):
            return None
        data = ole.openstream(name).read()
        kind = _sniff(data)
        if kind is None and compressed:  # 문서가 압축 저장이면 그림도 deflate일 수 있다
            try:
                data = zlib.decompress(data, -15)
                kind = _sniff(data)
            except zlib.error:
                return None
        return (data, kind) if kind else None

    reader = _Reader(styles, load_bin)
    doc = Document()
    sections = sorted(
        (e for e in ole.listdir() if e[0] == "BodyText"), key=lambda e: int(e[1][7:])
    )
    for i, entry in enumerate(sections):
        roots = _tree(_records(load("/".join(entry))))
        if i == 0:
            doc.page = _find_page(roots) or doc.page
        for node in roots:
            if node.tag == TAG_PARA_HEADER:
                reader.paragraph(node, doc.blocks)
    doc.header = reader.header or []
    doc.footer = reader.footer or []
    _apply_page_number(doc, reader.pagenum)
    return doc
