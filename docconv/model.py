"""형식에 독립적인 중간 문서 모델."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Run:
    text: str = ""
    size: float | None = None  # pt
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: str | None = None  # "RRGGBB", 검정이면 None
    font: str | None = None
    scale: int = 100  # 장평(%)
    spacing: int = 0  # 자간(글자 크기 대비 %, 음수는 좁게)
    field: str | None = None  # 자동 필드: "page"(현재 쪽), "pages"(전체 쪽수). 있으면 text는 비운다


@dataclass
class Picture:
    """문단 안의 그림(글자처럼 취급). 글 뒤에 이어 붙는다."""

    data: bytes = b""
    ext: str = "png"  # png | jpg | gif | bmp
    width: float = 0.0  # pt
    height: float = 0.0  # pt


@dataclass
class Paragraph:
    runs: list[Run] = field(default_factory=list)
    align: str = "left"  # left | center | right | justify
    line_spacing: float | None = None  # 배수 (1.6 = 160%)
    empty_size: float | None = None  # 빈 문단의 줄 높이를 정하는 글자 크기(pt)
    left_indent: float = 0.0  # pt
    first_indent: float = 0.0  # pt (음수면 내어쓰기)
    space_before: float = 0.0  # pt
    space_after: float = 0.0  # pt
    pictures: list[Picture] = field(default_factory=list)
    hosts_table: bool = False  # 글자 없이 바로 뒤의 표를 품고 있는 문단(HWP/HWPX의 표 앵커)

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


@dataclass(frozen=True)
class Side:
    """테두리 한 변. style: solid | dash | dot | dashdot | double"""

    style: str = "solid"
    width: float = 0.5  # pt
    color: str | None = None  # "RRGGBB", 검정이면 None


@dataclass(frozen=True)
class Border:
    """셀 테두리와 배경. 변이 None이면 선이 없다."""

    left: Side | None = None
    right: Side | None = None
    top: Side | None = None
    bottom: Side | None = None
    fill: str | None = None  # 배경색 "RRGGBB"


@dataclass
class Cell:
    blocks: list = field(default_factory=list)  # Paragraph | Table
    col: int = 0
    row: int = 0
    colspan: int = 1
    rowspan: int = 1
    width: float | None = None  # pt
    height: float | None = None  # pt
    border: Border | None = None
    margins: tuple[float, float, float, float] | None = None  # 칸 안쪽 여백 좌,우,상,하 (pt)
    valign: str = "center"  # top | center | bottom

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks if isinstance(b, Paragraph))


@dataclass
class Table:
    rows: int = 0
    cols: int = 0
    cells: list[Cell] = field(default_factory=list)
    padding: tuple[float, float, float, float] | None = None  # 표 기본 안쪽 여백 (pt)


@dataclass
class Page:
    width: float = 595.3  # pt (A4)
    height: float = 841.9
    left: float = 56.7
    right: float = 56.7
    top: float = 56.7  # 쪽 위에서 머리말 영역까지
    bottom: float = 56.7  # 쪽 아래에서 꼬리말 영역까지
    header: float = 42.5  # 머리말 영역 높이. 본문은 top+header에서 시작한다(한글 방식)
    footer: float = 42.5


@dataclass
class Document:
    blocks: list = field(default_factory=list)  # Paragraph | Table
    page: Page = field(default_factory=Page)
    header: list = field(default_factory=list)  # 모든 쪽 머리말 (Paragraph | Table)
    footer: list = field(default_factory=list)  # 모든 쪽 꼬리말

    def dump(self) -> str:
        out: list[str] = []

        def walk(blocks, ind=""):
            for b in blocks:
                if isinstance(b, Paragraph):
                    fm = ",".join(
                        f"{r.size:g}pt{'B' if r.bold else ''}{'I' if r.italic else ''}{'U' if r.underline else ''}"
                        for r in b.runs
                    )
                    out.append(f"{ind}P[{b.align} ls={b.line_spacing}] {b.text!r} <{fm or b.empty_size}>")
                else:
                    out.append(f"{ind}TABLE {b.rows}x{b.cols}")
                    for c in b.cells:
                        out.append(
                            f"{ind}  CELL r{c.row} c{c.col} span {c.rowspan}x{c.colspan} w={c.width} h={c.height}"
                        )
                        walk(c.blocks, ind + "    ")

        walk(self.blocks)
        return "\n".join(out)
