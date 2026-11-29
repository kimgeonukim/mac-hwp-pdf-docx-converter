"""문서 모델 <-> 편집기 HTML.

편집기는 모델을 HTML로 그려서 보여 주고, 저장할 때 편집된 HTML을 **원본 모델에 패치**한다.
HTML이 표현하지 못하는 정보(칸 폭, 테두리, 여백, 줄 레이아웃 등)는 원본 모델 그대로 둔다.
바뀌는 것은 글자(run)와 문단 정렬뿐이다.

식별: 각 블록은 data-bi(자기 목록 안의 번호), 표 칸은 data-ci, 그림은 data-pi로 원본과 이어진다.
"""
from __future__ import annotations

import base64
import copy
import html as _html
import re

from lxml import html as lh

from .model import Cell, Document, Paragraph, Picture, Run, Table

_FONT_FALLBACK = "'Apple SD Gothic Neo','Malgun Gothic',sans-serif"  # style="..." 안이라 작은따옴표만 쓴다
_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp"}
_CSS_BORDER = {"solid": "solid", "dash": "dashed", "dot": "dotted", "dashdot": "dashed", "double": "double"}
_BLOCK_TAGS = {"p", "div", "table", "h1", "h2", "h3", "ul", "ol", "li", "blockquote"}
_INLINE_TAGS = {"span", "b", "i", "u", "strong", "em", "font", "br", "a", "img", "s", "strike", "sub", "sup"}


# ---------------------------------------------------------------- 모델 -> HTML

def _esc(s: str) -> str:
    return _html.escape(s, quote=True)


def _run_html(r: Run) -> str:
    size = r.size or 10.0
    css = [f"font-size:{size:.2f}pt"]
    if r.bold:
        css.append("font-weight:700")
    if r.italic:
        css.append("font-style:italic")
    if r.underline:
        css.append("text-decoration:underline")
    if r.color:
        css.append(f"color:#{r.color}")
    if r.spacing:
        css.append(f"letter-spacing:{r.spacing / 100 * size:.2f}pt")
    if r.font:
        css.append(f"font-family:'{r.font.replace(chr(39), '')}',{_FONT_FALLBACK}")
    attrs = f' style="{_esc(";".join(css))}" data-font="{_esc(r.font or "")}" data-scale="{r.scale}" data-sp="{r.spacing}"'
    if r.field:
        label = "쪽" if r.field == "page" else "전체쪽수"
        return f'<span class="fld" contenteditable="false" data-field="{r.field}"{attrs}>‹{label}›</span>'
    body = _esc(r.text).replace("\n", "<br>")
    return f"<span{attrs}>{body}</span>"


def _picture_html(pic: Picture, k: int) -> str:
    mime = _MIME.get(pic.ext, "image/png")
    data = base64.b64encode(pic.data).decode("ascii")
    return (f'<img data-pi="{k}" src="data:{mime};base64,{data}" '
            f'style="width:{pic.width:.2f}pt;height:{pic.height:.2f}pt;vertical-align:bottom">')


def _para_html(p: Paragraph, bi: int) -> str:
    base = max((r.size or 0 for r in p.runs), default=0) or p.empty_size or 10.0
    css = [f"text-align:{p.align}", f"font-size:{base:.2f}pt"]
    if p.pictures:
        css.append("line-height:normal")
    elif p.line_spacing:
        css.append(f"line-height:{p.line_spacing * base:.2f}pt")
    css.append(f"margin:{p.space_before:.2f}pt 0 {p.space_after:.2f}pt 0")
    if p.first_indent < 0:  # 내어쓰기: 첫 줄은 left, 나머지는 left+|indent|
        css.append(f"padding-left:{p.left_indent - p.first_indent:.2f}pt;text-indent:{p.first_indent:.2f}pt")
    else:
        css.append(f"padding-left:{p.left_indent:.2f}pt;text-indent:{p.first_indent:.2f}pt")
    inner = "".join(_run_html(r) for r in p.runs)
    if p.runs and not p.runs[-1].field and p.runs[-1].text.endswith("\n"):
        inner += "<br>"  # 끝의 실제 줄바꿈이 브라우저의 자리표시 <br>과 합쳐져 사라지지 않게 하나 더 둔다
    inner += "".join(_picture_html(x, k) for k, x in enumerate(p.pictures))
    if not inner:
        inner = "<br>"
    first_font = next((r.font for r in p.runs if r.font), "") or ""
    return (f'<p data-bi="{bi}" data-size="{base:.2f}" data-font="{_esc(first_font)}" '
            f'style="{";".join(css)}">{inner}</p>')


def _border_css(cell: Cell) -> str:
    b = cell.border
    if b is None:
        return "border:0.5pt dotted #d0d0d0"  # 선 없는 칸은 편집용 흐린 점선(저장에는 영향 없음)

    def side(name: str, s) -> str:
        if s is None:
            return f"border-{name}:0.5pt dotted #e4e4e4"
        return f"border-{name}:{max(s.width, 0.5):.2f}pt {_CSS_BORDER.get(s.style, 'solid')} #{s.color or '000000'}"

    css = [side("left", b.left), side("right", b.right), side("top", b.top), side("bottom", b.bottom)]
    if b.fill:
        css.append(f"background:#{b.fill}")
    return ";".join(css)


def _table_html(t: Table, bi: int, host_bi: int | None) -> str:
    pad = t.padding or (5.1, 5.1, 1.41, 1.41)
    width = sum(c.width or 0 for c in t.cells if c.row == 0) or None
    rows: dict[int, list[tuple[int, Cell]]] = {}
    for ci, c in enumerate(t.cells):
        rows.setdefault(c.row, []).append((ci, c))
    trs = []
    for r in sorted(rows):
        tds = []
        for ci, c in sorted(rows[r], key=lambda x: x[1].col):
            m = c.margins or pad
            css = [_border_css(c), f"padding:{m[2]:.2f}pt {m[1]:.2f}pt {m[3]:.2f}pt {m[0]:.2f}pt",
                   f"vertical-align:{ {'top': 'top', 'bottom': 'bottom'}.get(c.valign, 'middle') }"]
            if c.width:
                css.append(f"width:{c.width:.2f}pt")
            if c.height:
                css.append(f"height:{c.height:.2f}pt")
            span = (f' colspan="{c.colspan}"' if c.colspan > 1 else "") + (f' rowspan="{c.rowspan}"' if c.rowspan > 1 else "")
            tds.append(f'<td data-ci="{ci}"{span} style="{";".join(css)}">{_blocks_html(c.blocks)}</td>')
        trs.append(f"<tr>{''.join(tds)}</tr>")
    wcss = f"width:{width:.2f}pt;" if width else ""
    host = f' data-hostbi="{host_bi}"' if host_bi is not None else ""
    return (f'<table data-bi="{bi}"{host} style="{wcss}border-collapse:collapse;table-layout:fixed">'
            f"{''.join(trs)}</table>")


def _blocks_html(blocks: list) -> str:
    out, i = [], 0
    while i < len(blocks):
        b = blocks[i]
        if isinstance(b, Paragraph) and b.hosts_table and i + 1 < len(blocks) and isinstance(blocks[i + 1], Table):
            out.append(_table_html(blocks[i + 1], i + 1, i))  # 표를 품은 빈 문단은 그리지 않고 표에 묶는다
            i += 2
            continue
        out.append(_para_html(b, i) if isinstance(b, Paragraph) else _table_html(b, i, None))
        i += 1
    return "".join(out)


def model_to_html(doc: Document) -> str:
    """편집기에 넣을 HTML. 머리말(#hdr), 본문(#body), 꼬리말(#ftr) 세 영역."""
    pg = doc.page
    parts = []
    if doc.header:
        parts.append(f'<div id="hdr" class="story" contenteditable="true">{_blocks_html(doc.header)}</div>')
    parts.append(f'<div id="body" contenteditable="true">{_blocks_html(doc.blocks)}</div>')
    if doc.footer:
        parts.append(f'<div id="ftr" class="story" contenteditable="true">{_blocks_html(doc.footer)}</div>')
    return "".join(parts)


# ---------------------------------------------------------------- HTML -> 모델

def _pt(value: str | None, default: float | None = None) -> float | None:
    if not value:
        return default
    m = re.match(r"\s*(-?[\d.]+)\s*(pt|px|em|rem)?", value)
    if not m:
        return default
    n = float(m.group(1))
    unit = m.group(2) or "px"
    return n * 0.75 if unit == "px" else n


def _css(el) -> dict[str, str]:
    out = {}
    for decl in (el.get("style") or "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _color(value: str) -> str | None:
    value = value.strip().lower()
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", value)
    if m:
        r, g, b = (int(x) for x in m.groups())
    elif re.fullmatch(r"#[0-9a-f]{6}", value):
        r, g, b = int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
    elif re.fullmatch(r"#[0-9a-f]{3}", value):
        r, g, b = (int(c * 2, 16) for c in value[1:])
    else:
        return None
    return None if (r, g, b) == (0, 0, 0) else f"{r:02X}{g:02X}{b:02X}"


def _style_from(el, st: dict) -> dict:
    """요소의 서식을 상속 서식 위에 얹는다."""
    st = dict(st)
    tag = el.tag
    if tag in ("b", "strong"):
        st["bold"] = True
    if tag in ("i", "em"):
        st["italic"] = True
    if tag == "u":
        st["underline"] = True
    css = _css(el)
    if "font-size" in css:
        v = _pt(css["font-size"])
        if v:
            st["size"] = round(v, 2)
    if "font-weight" in css:
        w = css["font-weight"].lower()
        st["bold"] = w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600)
    if "font-style" in css:
        st["italic"] = css["font-style"].lower() == "italic"
    deco = (css.get("text-decoration") or css.get("text-decoration-line") or "").lower()
    if deco:
        st["underline"] = "underline" in deco
    if "color" in css:
        st["color"] = _color(css["color"])
    if el.get("data-font") is not None:
        st["font"] = el.get("data-font") or None
    if el.get("data-scale"):
        st["scale"] = int(float(el.get("data-scale")))
    if el.get("data-sp") is not None and el.get("data-sp") != "":
        st["spacing"] = int(float(el.get("data-sp")))
    elif "letter-spacing" in css:
        ls = _pt(css["letter-spacing"], 0.0) or 0.0
        st["spacing"] = int(round(ls / (st.get("size") or 10.0) * 100))
    if tag == "font":  # 구형 execCommand 결과
        if el.get("color"):
            st["color"] = _color(el.get("color"))
    return st


def _mk_run(text: str, st: dict, field: str | None = None) -> Run:
    return Run(text, size=st.get("size"), bold=bool(st.get("bold")), italic=bool(st.get("italic")),
               underline=bool(st.get("underline")), color=st.get("color"), font=st.get("font"),
               scale=st.get("scale", 100), spacing=st.get("spacing", 0), field=field)


def _same(a: Run, b: Run) -> bool:
    return not a.field and not b.field and (a.size, a.bold, a.italic, a.underline, a.color, a.font, a.scale, a.spacing) == (
        b.size, b.bold, b.italic, b.underline, b.color, b.font, b.scale, b.spacing)


def _dom_runs(p_el, base: dict) -> list[Run]:
    tokens: list = []  # ("t", text, style) | ("br", style) | ("f", Run)

    def walk(el, st):
        if el.text:
            tokens.append(("t", el.text, st))
        for ch in el:
            tag = ch.tag
            if not isinstance(tag, str):  # 주석 등
                if ch.tail:
                    tokens.append(("t", ch.tail, st))
                continue
            if tag == "br":
                tokens.append(("br", st))
            elif tag == "img":
                pass
            elif ch.get("data-field"):
                tokens.append(("f", _mk_run("", _style_from(ch, st), ch.get("data-field"))))
            else:
                walk(ch, _style_from(ch, st))
            if ch.tail:
                tokens.append(("t", ch.tail, st))

    walk(p_el, base)
    if tokens and tokens[-1][0] == "br":  # 브라우저가 끝에 넣는 자리표시 <br> 하나(실제 줄바꿈은 남긴다)
        tokens.pop()
    runs: list[Run] = []
    for tk in tokens:
        if tk[0] == "f":
            runs.append(tk[1])
            continue
        text, st = ("\n", tk[1]) if tk[0] == "br" else (tk[1], tk[2])
        text = text.replace("\xa0", " ").replace("​", "")
        if not text:
            continue
        r = _mk_run(text, st)
        if runs and _same(runs[-1], r):
            runs[-1].text += text
        else:
            runs.append(r)
    return runs


def _apply_para(orig: Paragraph | None, el, fallback: Paragraph | None) -> Paragraph:
    p = copy.deepcopy(orig if orig is not None else (fallback or Paragraph()))
    if orig is None:
        p.pictures, p.hosts_table = [], False
    css = _css(el)
    align = (css.get("text-align") or el.get("align") or "").lower()
    if align in ("left", "center", "right", "justify"):
        p.align = align
    try:  # data-size는 이미 pt 단위다(단위 없는 값을 px로 보면 0.75배가 된다)
        data_size = float(el.get("data-size"))
    except (TypeError, ValueError):
        data_size = None
    base = {"size": data_size or p.empty_size,
            "font": el.get("data-font") or None}
    old_pics = list(orig.pictures) if orig is not None else []
    runs = _dom_runs(el, base)
    # 서식이 없는 글자(새로 친 글)는 문단의 글자 크기를 따른다
    for r in runs:
        if r.size is None:
            r.size = base["size"]
    p.runs = runs
    p.pictures = [old_pics[int(i.get("data-pi"))] for i in el.iter("img")
                  if i.get("data-pi") is not None and int(i.get("data-pi")) < len(old_pics)]
    if orig is None and base["size"]:  # 원본이 있는 문단은 원래 값을 유지한다
        p.empty_size = base["size"]
    return p


def _normalize(container) -> list:
    """컨테이너의 자식을 블록 요소 목록으로 만든다. 블록 밖의 글/인라인은 가상 <p>로 묶는다."""
    out, pending = [], []

    def flush():
        if pending:
            p = lh.Element("p")
            first = pending[0]
            if isinstance(first, str):
                p.text = first
            for node in pending:
                if not isinstance(node, str):
                    p.append(node)
            if all(isinstance(n, str) and not n.strip() for n in pending):
                pending.clear()
                return
            out.append(p)
            pending.clear()

    if container.text and container.text.strip():
        pending.append(container.text)
    for ch in container:
        tag = ch.tag if isinstance(ch.tag, str) else ""
        if tag in ("p", "table") or tag in ("div", "h1", "h2", "h3", "li", "blockquote"):
            flush()
            out.append(ch)
        elif tag in _INLINE_TAGS:
            tail = ch.tail
            ch.tail = None
            pending.append(ch)
            if tail and tail.strip():
                pending.append(tail)
        if tag in ("p", "table") or tag in ("div", "h1", "h2", "h3", "li", "blockquote"):
            if ch.tail and ch.tail.strip():
                pending.append(ch.tail)
    flush()
    return out


def _rebuild(orig_blocks: list, container) -> list:
    used: set[int] = set()
    out: list = []
    last_para: Paragraph | None = None
    for el in _normalize(container):
        tag = el.tag
        bi = int(el.get("data-bi", -1)) if el.get("data-bi", "").lstrip("-").isdigit() else -1
        if tag == "table":
            t = orig_blocks[bi] if 0 <= bi < len(orig_blocks) and isinstance(orig_blocks[bi], Table) and bi not in used else None
            if t is None:
                continue  # 새 표는 만들지 않는다(표 구조 편집은 지원 범위 밖)
            used.add(bi)
            hb = el.get("data-hostbi")
            if hb is not None and hb.isdigit() and int(hb) < len(orig_blocks):
                host = copy.deepcopy(orig_blocks[int(hb)])
                out.append(host)
                used.add(int(hb))
            out.append(_apply_table(t, el))
            continue
        orig = orig_blocks[bi] if 0 <= bi < len(orig_blocks) and isinstance(orig_blocks[bi], Paragraph) and bi not in used else None
        fallback = last_para if orig is None else None
        if orig is None and 0 <= bi < len(orig_blocks) and isinstance(orig_blocks[bi], Paragraph):
            fallback = orig_blocks[bi]  # 엔터로 쪼개진 문단: 원래 문단의 서식을 이어받는다
        if orig is not None:
            used.add(bi)
        para = _apply_para(orig, el, fallback)
        out.append(para)
        last_para = para
    return out


def _apply_table(orig: Table, el) -> Table:
    t = copy.deepcopy(orig)
    seen: set[int] = set()
    for td in el.iter("td"):
        ci = td.get("data-ci")
        if ci is None or not ci.isdigit() or int(ci) >= len(orig.cells) or int(ci) in seen:
            continue
        ci = int(ci)
        seen.add(ci)
        blocks = _rebuild(orig.cells[ci].blocks, td)
        if not blocks and orig.cells[ci].blocks:  # 칸이 완전히 비면 빈 문단 하나는 남긴다
            blocks = [copy.deepcopy(orig.cells[ci].blocks[0])]
            blocks[0].runs, blocks[0].pictures = [], []
        t.cells[ci].blocks = blocks
    return t


def html_to_model(original: Document, html: str) -> Document:
    """편집된 HTML을 원본 모델에 반영한 새 모델. 원본은 건드리지 않는다."""
    root = lh.fragment_fromstring(html, create_parent="div")
    doc = copy.deepcopy(original)

    def find(i: str):
        found = root.xpath(f'.//*[@id="{i}"]')
        return found[0] if found else None

    body, hdr, ftr = find("body"), find("hdr"), find("ftr")
    if body is not None:
        doc.blocks = _rebuild(original.blocks, body)
    if hdr is not None:
        doc.header = _rebuild(original.header, hdr)
    if ftr is not None:
        doc.footer = _rebuild(original.footer, ftr)
    return doc
