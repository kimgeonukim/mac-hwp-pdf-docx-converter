"""전체 회귀 테스트: 변환 경로, HWPX 검증, 편집기 왕복, 한글 파일 점검.

    .venv/bin/python tests/regress.py [한글파일 목록 txt]

테스트용 문서는 직접 만들고, 한글 파일 목록(한 줄에 경로 하나)을 주면 check_hwp.py 점검도 돌린다.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from docx import Document  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: E402
from docx.oxml import parse_xml  # noqa: E402
from docx.oxml.ns import nsdecls  # noqa: E402
from docx.shared import Cm, Pt, RGBColor  # noqa: E402

from docconv.engine import ROUTES, convert  # noqa: E402

fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'OK  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        fails.append(name)


def make_fixtures(d: Path) -> dict[str, Path]:
    import pymupdf

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 160, 100))
    for x in range(160):
        for y in range(100):
            pix.set_pixel(x, y, (200, 60, 60) if (x // 20 + y // 20) % 2 else (60, 60, 200))
    img = d / "img.png"
    pix.save(str(img))

    doc = Document()  # 서식, 표(병합), 그림, 머리말/꼬리말, 쪽 번호, 글상자, 하이퍼링크
    sec = doc.sections[0]
    sec.header.is_linked_to_previous = False
    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.add_run("머리말").bold = True
    sec.footer.is_linked_to_previous = False
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp._p.append(parse_xml('<w:fldSimple %s w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>' % nsdecls("w")))
    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = h.add_run("종합 테스트 문서")
    r.bold, r.font.size = True, Pt(20)
    p = doc.add_paragraph()
    for text, kw in (("굵게 ", {"bold": True}), ("기울임 ", {"italic": True}), ("밑줄 ", {"underline": True})):
        setattr(p.add_run(text), *next(iter(kw.items())))
    p.add_run("빨강").font.color.rgb = RGBColor(0xC0, 0, 0)
    p._p.append(parse_xml('<w:hyperlink %s w:anchor="x"><w:r><w:t>링크글</w:t></w:r></w:hyperlink>' % nsdecls("w")))
    q = doc.add_paragraph("가나다라마바사 " * 10)
    q.paragraph_format.first_line_indent, q.paragraph_format.left_indent = Cm(-1), Cm(1)
    doc.add_paragraph().add_run().add_picture(str(img), width=Cm(4))
    t = doc.add_table(rows=3, cols=3)
    t.style = "Table Grid"
    t.cell(0, 0).merge(t.cell(0, 1)).text = "병합"
    t.cell(1, 0).merge(t.cell(2, 0)).text = "세로"
    t.cell(0, 2).text = "C"
    doc.add_paragraph("표 뒤 문단")
    out = {"fixture": d / "fixture.docx"}
    doc.save(str(out["fixture"]))
    return out


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    fx = make_fixtures(tmp)["fixture"]

    # 1) 변환 경로: 만들 수 있는 모든 (원본, 결과) 조합
    import pymupdf

    outs: dict[str, Path] = {"docx": fx}
    outs["pdf"] = convert(fx, "pdf", tmp / "p")
    outs["hwpx"] = convert(fx, "hwpx", tmp / "h")
    outs["hwp_via_hwpx"] = outs["hwpx"]
    for (src, dst) in sorted(ROUTES):
        if src == "hwp" or src not in outs:
            continue
        try:
            o = convert(outs[src], dst, tmp / f"{src}_{dst}")
            check(f"경로 {src}→{dst}", o.is_file() and o.stat().st_size > 0, f"({o.stat().st_size}B)")
        except Exception as e:  # noqa: BLE001
            check(f"경로 {src}→{dst}", False, f"{type(e).__name__}: {e}")

    # 2) HWPX 스키마/패키지 검증
    for name, f in (("DOCX→HWPX", outs["hwpx"]),):
        v = ROOT / ".venv/bin/hwpx-validate"
        ok = "passed" in subprocess.run([str(v), str(f)], capture_output=True, text=True).stdout
        check(f"HWPX 스키마 검증 {name}", ok)

    # 3) 한글 글자가 PDF에 그려지는지 (폰트 설정 회귀)
    pdf = pymupdf.open(str(outs["pdf"]))
    fonts = [f[3] for f in pdf[0].get_fonts()]
    check("PDF에 한글 폰트", any("Gothic" in f or "Hiragino" in f or "Nanum" in f for f in fonts), str(fonts[:2]))
    check("PDF에 글자", "종합" in pdf[0].get_text())

    # 4) 편집기 왕복: 편집 없이 열었다 저장하면 같은가
    from docconv.docx_reader import read_docx
    from docconv.htmlmap import html_to_model, model_to_html
    from roundtrip_html import cmp, norm

    doc = read_docx(fx)
    bad: list = []
    cmp(norm(doc), norm(html_to_model(doc, model_to_html(doc))), "doc", bad)
    check("편집기 왕복(편집 없음) 불일치 0", not bad, str(bad[:2]))

    # 5) 한글 파일 점검(선택)
    if len(sys.argv) > 1:
        paths = [l.strip() for l in Path(sys.argv[1]).read_text().splitlines() if l.strip()]
        r = subprocess.run([sys.executable, str(ROOT / "check_hwp.py"), *paths], capture_output=True, text=True)
        lines = [l for l in r.stdout.splitlines() if l.startswith("파일=")]
        ok_conv = sum("변환=OOO" in l for l in lines)
        ok_val = sum("HWPX검증=통과" in l for l in lines)
        check(f"한글 파일 {len(lines)}개 변환", ok_conv == len(lines), f"({ok_conv}/{len(lines)})")
        check(f"한글 파일 {len(lines)}개 HWPX 검증", ok_val == len(lines), f"({ok_val}/{len(lines)})")

    print("\n실패:", fails if fails else "없음")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
