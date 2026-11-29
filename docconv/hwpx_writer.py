"""중간 모델 -> HWPX.

한컴 구조의 빈 문서(data/Skeleton.hwpx)를 뼈대로 쓰고, header.xml에 글꼴·글자 모양·문단 모양·
테두리를 덧붙이고, section0.xml 본문을 모델로 채운다.
"""
from __future__ import annotations

import copy
import random
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree

from .borders import STYLE_TO_HWPX, snap_mm
import hashlib

from .model import Border, Cell, Document, Paragraph, Picture, Run, Side, Table

SKELETON = Path(__file__).resolve().parent / "data" / "Skeleton.hwpx"

NS = {
    "hh": "http://www.hancom.co.kr/hwpml/2011/head",
    "hp": "http://www.hancom.co.kr/hwpml/2011/paragraph",
    "hc": "http://www.hancom.co.kr/hwpml/2011/core",
    "hs": "http://www.hancom.co.kr/hwpml/2011/section",
}
_NSDECL = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
HWPUNIT_ONE_PT = 100  # 1pt = 100 HWPUNIT
DEFAULT_FONT = "함초롬바탕"
DEFAULT_SIZE = 10.0
_ALIGN = {"left": "LEFT", "center": "CENTER", "right": "RIGHT", "justify": "JUSTIFY"}

def _hu(pt: float) -> int:
    return int(round(pt * HWPUNIT_ONE_PT))


class _Header:
    """header.xml에 글꼴/글자 모양/문단 모양을 모으고 id를 돌려준다."""

    def __init__(self, xml: bytes):
        self.root = etree.fromstring(xml)
        self.fonts: dict[str, int] = {}
        self.char: dict[tuple, int] = {}
        self.para: dict[tuple, int] = {}
        self._next_char = self._count("charProperties")
        self._next_para = self._count("paraProperties")
        self.borders: dict[Border | None, int] = {}
        self._next_border = self._count("borderFills") + 1
        self._new_borders: list[str] = []
        self._new_char: list[str] = []
        self._new_para: list[str] = []
        faces = self.root.find(".//hh:fontfaces/hh:fontface", NS)
        self._next_font = len(faces.findall("hh:font", NS))
        self._new_fonts: list[str] = []

    def _count(self, tag: str) -> int:
        return len(self.root.find(f".//hh:{tag}", NS))

    def font_id(self, name: str | None) -> int:
        name = name or DEFAULT_FONT
        if name == "함초롬바탕":
            return 1
        if name == "함초롬돋움":
            return 0
        if name not in self.fonts:
            self.fonts[name] = self._next_font + len(self.fonts)
            self._new_fonts.append(name)
        return self.fonts[name]

    def border_id(self, bd: Border | None) -> int:
        """셀 테두리/배경 -> borderFill id. 선·배경이 없어도 id를 하나 만든다."""
        if bd not in self.borders:
            idn = self._next_border + len(self._new_borders)

            def line(tag: str, sd: Side | None) -> str:
                if sd is None:
                    return f'<hh:{tag} type="NONE" width="0.1 mm" color="#000000"/>'
                return (f'<hh:{tag} type="{STYLE_TO_HWPX.get(sd.style, "SOLID")}" '
                        f'width="{snap_mm(sd.width):g} mm" color="#{sd.color or "000000"}"/>')

            # 실제 한컴 파일은 fillBrush를 hc(core) 네임스페이스로 쓴다(hh로 쓰면 한컴이 배경을 무시한다)
            fill = (f'<hc:fillBrush><hc:winBrush faceColor="#{bd.fill}" hatchColor="#999999" alpha="0"/></hc:fillBrush>'
                    if bd and bd.fill else "")
            self._new_borders.append(
                f'<hh:borderFill {_NSDECL} id="{idn}" threeD="0" shadow="0" centerLine="NONE" '
                'breakCellSeparateLine="0"><hh:slash type="NONE" Crooked="0" isCounter="0"/>'
                '<hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
                f'{line("leftBorder", bd.left if bd else None)}{line("rightBorder", bd.right if bd else None)}'
                f'{line("topBorder", bd.top if bd else None)}{line("bottomBorder", bd.bottom if bd else None)}'
                f'<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>{fill}</hh:borderFill>'
            )
            self.borders[bd] = idn
        return self.borders[bd]

    def char_id(self, r: Run | None, size: float | None = None) -> int:
        size = (r.size if r and r.size else size) or DEFAULT_SIZE
        key = (size, bool(r and r.bold), bool(r and r.italic), bool(r and r.underline),
               (r.color if r else None), (r.font if r else None),
               (r.scale if r else 100), (r.spacing if r else 0))
        if key not in self.char:
            fid = self.font_id(key[5])
            col = f"#{key[4]}" if key[4] else "#000000"
            under = ('<hh:underline type="BOTTOM" shape="SOLID" color="#000000"/>' if key[3]
                     else '<hh:underline type="NONE" shape="SOLID" color="#000000"/>')
            idn = self._next_char + len(self._new_char)
            all7 = lambda v: " ".join(f'{k}="{v}"' for k in
                                      ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"))
            self._new_char.append(
                f'<hh:charPr {_NSDECL} id="{idn}" height="{int(round(size * 100))}" textColor="{col}" '
                'shadeColor="none" useFontSpace="0" useKerning="0" symMark="NONE" borderFillIDRef="2">'
                f'<hh:fontRef {all7(fid)}/><hh:ratio {all7(key[6])}/><hh:spacing {all7(key[7])}/>'
                f'<hh:relSz {all7(100)}/><hh:offset {all7(0)}/>'
                f'{"<hh:italic/>" if key[2] else ""}{"<hh:bold/>" if key[1] else ""}{under}'
                '<hh:strikeout shape="NONE" color="#000000"/><hh:outline type="NONE"/>'
                '<hh:shadow type="NONE" color="#C0C0C0" offsetX="10" offsetY="10"/></hh:charPr>'
            )
            self.char[key] = idn
        return self.char[key]

    def para_id(self, p: Paragraph) -> int:
        key = (p.align, p.line_spacing, round(p.left_indent, 2), round(p.first_indent, 2),
               round(p.space_before, 2), round(p.space_after, 2))
        if key not in self.para:
            idn = self._next_para + len(self._new_para)
            ls = int(round((p.line_spacing or 1.6) * 100))

            def margin(k: int) -> str:  # k=1: 실제 HWPUNIT(case), k=2: 한글 바이너리 단위(default)
                return ("<hh:margin>"
                        f'<hc:intent value="{_hu(p.first_indent) * k}" unit="HWPUNIT"/>'
                        f'<hc:left value="{_hu(p.left_indent) * k}" unit="HWPUNIT"/>'
                        '<hc:right value="0" unit="HWPUNIT"/>'
                        f'<hc:prev value="{_hu(p.space_before) * k}" unit="HWPUNIT"/>'
                        f'<hc:next value="{_hu(p.space_after) * k}" unit="HWPUNIT"/></hh:margin>'
                        f'<hh:lineSpacing type="PERCENT" value="{ls}" unit="HWPUNIT"/>')

            self._new_para.append(
                f'<hh:paraPr {_NSDECL} id="{idn}" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="1" '
                'suppressLineNumbers="0" checked="0" textDir="LTR">'
                f'<hh:align horizontal="{_ALIGN.get(p.align, "LEFT")}" vertical="BASELINE"/>'
                '<hh:heading type="NONE" idRef="0" level="0"/>'
                '<hh:breakSetting breakLatinWord="KEEP_WORD" breakNonLatinWord="BREAK_WORD" widowOrphan="0" '
                'keepWithNext="0" keepLines="0" pageBreakBefore="0" lineWrap="BREAK"/>'
                '<hh:autoSpacing eAsianEng="0" eAsianNum="0"/>'
                '<hp:switch><hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">'
                f'{margin(1)}</hp:case><hp:default>{margin(2)}</hp:default></hp:switch>'
                '<hh:border borderFillIDRef="2" offsetLeft="0" offsetRight="0" offsetTop="0" offsetBottom="0" '
                'connect="0" ignoreMargin="0"/></hh:paraPr>'
            )
            self.para[key] = idn
        return self.para[key]

    def serialize(self) -> bytes:
        r = self.root
        for face in r.findall(".//hh:fontfaces/hh:fontface", NS):
            proto = face.find("hh:font", NS)
            for name in self._new_fonts:
                f = copy.deepcopy(proto)
                f.set("id", str(self.fonts[name]))
                f.set("face", name)
                face.append(f)
            face.set("fontCnt", str(len(face.findall("hh:font", NS))))

        def append(tag: str, items: list[str]):
            parent = r.find(f".//hh:{tag}", NS)
            for s in items:
                parent.append(etree.fromstring(s))
            parent.set("itemCnt", str(len(parent)))

        append("borderFills", self._new_borders)
        append("charProperties", self._new_char)
        append("paraProperties", self._new_para)
        return etree.tostring(r, xml_declaration=True, encoding="UTF-8", standalone=True)


_MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp"}


class _Body:
    def __init__(self, header: _Header):
        self.h = header
        self.bins: dict[str, tuple[str, bytes]] = {}  # 해시 -> (BIN0001, 확장자/바이트)
        self.bin_files: list[tuple[str, str, bytes]] = []  # (id, ext, data)
        self._ids = random.Random(1).sample(range(10**8, 2 * 10**9), 100000)
        self._n = 0

    def _id(self) -> int:
        self._n += 1
        return self._ids[self._n]

    @staticmethod
    def _text(s: str) -> str:
        out = []
        for i, line in enumerate(s.split("\n")):
            if i:
                out.append("<hp:lineBreak/>")
            for j, part in enumerate(line.split("\t")):
                if j:
                    out.append('<hp:tab width="4000" leader="0" type="1"/>')
                out.append(escape(part))
        return "".join(out)

    def _bin_id(self, pic: Picture) -> str:
        key = hashlib.sha1(pic.data).hexdigest()
        if key not in self.bins:
            bid = f"BIN{len(self.bin_files) + 1:04d}"
            self.bins[key] = (bid, pic.ext)
            self.bin_files.append((bid, pic.ext, pic.data))
        return self.bins[key][0]

    def picture(self, pic: Picture) -> str:
        w, h = _hu(pic.width), _hu(pic.height)
        pid = self._id()
        return (
            f'<hp:pic id="{pid}" zOrder="0" numberingType="PICTURE" textWrap="SQUARE" textFlow="BOTH_SIDES" '
            f'lock="0" dropcapstyle="None" href="" groupLevel="0" instid="{pid}" reverse="0">'
            f'<hp:offset x="0" y="0"/><hp:orgSz width="{w}" height="{h}"/><hp:curSz width="{w}" height="{h}"/>'
            '<hp:flip horizontal="0" vertical="0"/>'
            f'<hp:rotationInfo angle="0" centerX="{w // 2}" centerY="{h // 2}" rotateimage="1"/>'
            '<hp:renderingInfo><hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            '<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
            f'<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="{w}" y="0"/><hc:pt2 x="{w}" y="{h}"/>'
            f'<hc:pt3 x="0" y="{h}"/></hp:imgRect><hp:imgClip left="0" right="{w}" top="0" bottom="{h}"/>'
            f'<hp:inMargin left="0" right="0" top="0" bottom="0"/><hp:imgDim dimwidth="{w}" dimheight="{h}"/>'
            f'<hc:img binaryItemIDRef="{self._bin_id(pic)}" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
            f'<hp:effects/><hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>'
            '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
            'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
            '<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:shapeComment/></hp:pic>'
        )

    def _run_xml(self, r: Run) -> str:
        cid = self.h.char_id(r)
        if r.field:  # 한컴이 쓰는 자동 쪽 번호: 글 안의 autoNum (전체 쪽수는 TOTAL_PAGE)
            nt = "TOTAL_PAGE" if r.field == "pages" else "PAGE"
            return (f'<hp:run charPrIDRef="{cid}"><hp:ctrl><hp:autoNum num="1" numType="{nt}">'
                    '<hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar="" supscript="0"/>'
                    '</hp:autoNum></hp:ctrl></hp:run>')
        return f'<hp:run charPrIDRef="{cid}"><hp:t>{self._text(r.text)}</hp:t></hp:run>'

    def first_char_id(self, p: Paragraph) -> int:
        return self.h.char_id(p.runs[0]) if p.runs else self.h.char_id(None, p.empty_size)

    def paragraph(self, p: Paragraph, table: Table | None = None) -> str:
        """문단 하나. table이 있으면 그 문단의 run 안에 표를 앵커한다(HWP의 표 구조)."""
        pid = self.h.para_id(p)
        if p.runs:
            runs = "".join(self._run_xml(r) for r in p.runs)
            if table is not None:
                runs += f'<hp:run charPrIDRef="{self.first_char_id(p)}">{self.table(table)}<hp:t/></hp:run>'
        elif p.pictures and table is None:
            runs = ""  # 그림만 있는 문단: 빈 글 run은 만들지 않는다
        else:
            tbl = self.table(table) if table is not None else ""
            runs = f'<hp:run charPrIDRef="{self.first_char_id(p)}">{tbl}<hp:t/></hp:run>'
        for pic in p.pictures:
            runs += f'<hp:run charPrIDRef="{self.first_char_id(p)}">{self.picture(pic)}</hp:run>'
        return (f'<hp:p id="{self._id()}" paraPrIDRef="{pid}" styleIDRef="0" pageBreak="0" columnBreak="0" '
                f'merged="0">{runs}</hp:p>')

    def blocks(self, bl: list) -> str:
        out, i = [], 0
        while i < len(bl):
            b = bl[i]
            if isinstance(b, Paragraph) and b.hosts_table and i + 1 < len(bl) and isinstance(bl[i + 1], Table):
                out.append(self.paragraph(b, bl[i + 1]))
                i += 2
                continue
            out.append(self._block(b))
            i += 1
        return "".join(out)

    def table_para(self, t: Table) -> str:
        return (f'<hp:p id="{self._id()}" paraPrIDRef="{self.h.para_id(Paragraph())}" styleIDRef="0" '
                f'pageBreak="0" columnBreak="0" merged="0"><hp:run charPrIDRef="{self.h.char_id(None)}">'
                f'{self.table(t)}<hp:t/></hp:run></hp:p>')

    def table(self, t: Table) -> str:
        rows, cols = max(t.rows, 1), max(t.cols, 1)
        colw: dict[int, int] = {}
        for c in t.cells:
            if c.colspan == 1 and c.width:
                colw.setdefault(c.col, _hu(c.width))
        for ci in range(cols):
            colw.setdefault(ci, 4000)
        rowh: dict[int, int] = {}
        for c in t.cells:
            if c.rowspan == 1:
                rowh[c.row] = max(rowh.get(c.row, 0), _hu(c.height or 0))
        for ri in range(rows):
            rowh[ri] = max(rowh.get(ri, 0), 564)
        by_row: dict[int, list[Cell]] = {}
        for c in t.cells:
            by_row.setdefault(c.row, []).append(c)
        pl, pr, pt_, pb = (_hu(v) for v in t.padding) if t.padding else (510, 510, 141, 141)
        trs = []
        for ri in range(rows):
            tcs = []
            for c in sorted(by_row.get(ri, []), key=lambda c: c.col):
                # 칸이 자기 폭/높이를 가지면 그대로 쓴다(한글은 행마다 열 나눔이 다른 표를 허용한다).
                # 없을 때만 열/행 크기의 합으로 계산한다.
                w = _hu(c.width) if c.width else sum(colw.get(c.col + k, 4000) for k in range(c.colspan))
                h = _hu(c.height) if c.height else sum(rowh.get(c.row + k, 564) for k in range(c.rowspan))
                inner = self.blocks(c.blocks) or self.paragraph(Paragraph())
                ml, mr, mt, mb = (_hu(v) for v in c.margins) if c.margins else (pl, pr, pt_, pb)
                valign = {"top": "TOP", "bottom": "BOTTOM"}.get(c.valign, "CENTER")
                tcs.append(
                    f'<hp:tc name="" header="0" hasMargin="{1 if c.margins else 0}" protect="0" editable="0" dirty="0" '
                    f'borderFillIDRef="{self.h.border_id(c.border)}"><hp:subList id="" textDirection="HORIZONTAL" '
                    f'lineWrap="BREAK" vertAlign="{valign}" linkListIDRef="0" linkListNextIDRef="0" textWidth="0" '
                    f'textHeight="0" hasTextRef="0" hasNumRef="0">{inner}</hp:subList>'
                    f'<hp:cellAddr colAddr="{c.col}" rowAddr="{c.row}"/>'
                    f'<hp:cellSpan colSpan="{c.colspan}" rowSpan="{c.rowspan}"/>'
                    f'<hp:cellSz width="{w}" height="{h}"/>'
                    f'<hp:cellMargin left="{ml}" right="{mr}" top="{mt}" bottom="{mb}"/></hp:tc>'
                )
            trs.append(f"<hp:tr>{''.join(tcs)}</hp:tr>")
        return (
            f'<hp:tbl id="{self._id()}" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" '
            'textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" pageBreak="CELL" repeatHeader="0" '
            f'rowCnt="{rows}" colCnt="{cols}" cellSpacing="0" borderFillIDRef="{self.h.border_id(None)}" noAdjust="0">'
            f'<hp:sz width="{sum(colw.values())}" widthRelTo="ABSOLUTE" height="{sum(rowh.values())}" '
            'heightRelTo="ABSOLUTE" protect="0"/>'
            '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
            'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
            '<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
            f'<hp:inMargin left="{pl}" right="{pr}" top="{pt_}" bottom="{pb}"/>'
            f'{"".join(trs)}</hp:tbl>'
        )

    def _block(self, b) -> str:
        return self.paragraph(b) if isinstance(b, Paragraph) else self.table_para(b)


def _page_xml(section_xml: str, doc: Document) -> str:
    """뼈대 section의 pagePr을 문서 용지 설정으로 바꾼다."""
    import re

    pg = doc.page
    landscape = "NARROWLY" if pg.width > pg.height else "WIDELY"
    new = (f'<hp:pagePr landscape="{landscape}" width="{_hu(pg.width)}" height="{_hu(pg.height)}" '
           f'gutterType="LEFT_ONLY"><hp:margin header="{_hu(pg.header)}" footer="{_hu(pg.footer)}" gutter="0" '
           f'left="{_hu(pg.left)}" right="{_hu(pg.right)}" top="{_hu(pg.top)}" bottom="{_hu(pg.bottom)}"/></hp:pagePr>')
    return re.sub(r"<hp:pagePr .*?</hp:pagePr>", new, section_xml, count=1, flags=re.S)


def _story_xml(body: "_Body", doc: Document, tag: str, blocks: list) -> str:
    """머리말/꼬리말 컨트롤. 구역 설정 run 안에 들어간다."""
    if not blocks:
        return ""
    pg = doc.page
    width = _hu(pg.width - pg.left - pg.right)
    height = _hu(pg.header if tag == "header" else pg.footer)
    valign = "TOP" if tag == "header" else "BOTTOM"
    return (
        f'<hp:ctrl><hp:{tag} id="{body._id()}" applyPageType="BOTH"><hp:subList id="" textDirection="HORIZONTAL" '
        f'lineWrap="BREAK" vertAlign="{valign}" linkListIDRef="0" linkListNextIDRef="0" textWidth="{width}" '
        f'textHeight="{height}" hasTextRef="0" hasNumRef="0">{body.blocks(blocks)}</hp:subList></hp:{tag}></hp:ctrl>'
    )


def write_hwpx(doc: Document, path: Path) -> None:
    with zipfile.ZipFile(SKELETON) as zin:
        files = {n: zin.read(n) for n in zin.namelist()}
        order = zin.namelist()

    header = _Header(files["Contents/header.xml"])
    body = _Body(header)

    sec = files["Contents/section0.xml"].decode("utf-8")
    sec = _page_xml(sec, doc)
    # 뼈대 첫 문단: secPr(구역 설정)을 가진 run 하나 + 빈 run + linesegarray
    start = sec.index("<hp:p ")
    carrier_end = sec.index("</hp:run>", sec.index("</hp:secPr>")) + len("</hp:run>")
    secpr_run = sec[start:carrier_end]  # <hp:p ...><hp:run ...><hp:secPr>...</hp:ctrl></hp:run>
    head = sec[:start]

    # 머리말/꼬리말은 구역 설정 run 안에 넣는다(secPr, colPr 컨트롤 뒤)
    hf = _story_xml(body, doc, "header", doc.header) + _story_xml(body, doc, "footer", doc.footer)
    if hf:
        end = secpr_run.rindex("</hp:run>")
        secpr_run = secpr_run[:end] + hf + secpr_run[end:]

    blocks = list(doc.blocks)
    parts: list[str] = []
    first = blocks[0] if blocks else None
    if isinstance(first, Paragraph):
        # secPr 문단에 첫 문단의 서식과 내용을 얹는다
        cut = secpr_run.index(">") + 1
        open_tag, rest = secpr_run[:cut], secpr_run[cut:]
        open_tag = open_tag.replace('paraPrIDRef="0"', f'paraPrIDRef="{header.para_id(first)}"', 1)
        rest = rest.replace('charPrIDRef="0"', f'charPrIDRef="{body.first_char_id(first)}"', 1)
        host = blocks[1] if first.hosts_table and len(blocks) > 1 and isinstance(blocks[1], Table) else None
        runs = body.paragraph(first, host)
        runs = runs[runs.index(">") + 1 : -len("</hp:p>")]
        parts.append(open_tag + rest + runs + "</hp:p>")
        blocks = blocks[2:] if host is not None else blocks[1:]
    else:
        parts.append(secpr_run + '<hp:run charPrIDRef="0"><hp:t/></hp:run></hp:p>')
    parts.append(body.blocks(blocks))
    files["Contents/section0.xml"] = (head + "".join(parts) + "</hs:sec>").encode("utf-8")
    files["Contents/header.xml"] = header.serialize()

    hpf = files["Contents/content.hpf"].decode("utf-8").replace("synthetic-fixture-author", "docconv")
    items = ""
    for bid, ext, data in body.bin_files:
        name = f"BinData/{bid}.{ext}"
        files[name] = data
        order.append(name)
        items += f'<opf:item id="{bid}" href="{name}" media-type="{_MIME.get(ext, "image/png")}" isEmbeded="1"/>'
    hpf = hpf.replace("</opf:manifest>", items + "</opf:manifest>", 1)
    files["Contents/content.hpf"] = hpf.encode("utf-8")
    preview = "\r\n".join(b.text for b in doc.blocks if isinstance(b, Paragraph) and b.text.strip())
    files["Preview/PrvText.txt"] = preview.encode("utf-8")

    with zipfile.ZipFile(path, "w") as zout:
        for n in order:  # mimetype을 맨 앞에, 압축 없이
            comp = zipfile.ZIP_STORED if n == "mimetype" else zipfile.ZIP_DEFLATED
            zout.writestr(n, files[n], compress_type=comp)
