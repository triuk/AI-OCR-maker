"""Generated scans of laid-out pages: text printed into given boxes, so layout and reading order are known.

A page is a list of Print items (and Rule items, printed lines, and Sketch items, a line of text running out of a
drawing). Each one names its role in the ground truth (`key`), so a test can find the
block holding it by its first word and state the expected reading order as a list of keys.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf

from pdfs import czech_font_buffer


@dataclass(frozen=True)
class Print:
    key: str
    rect: tuple[float, float, float, float]
    text: str
    size: float = 11
    frame: bool = False  # a printed frame around the text, as around an ad
    shade: bool = False  # a halftone grey background under the text, as under a boxed notice
    turn: int = 0  # printed turned by this many degrees counterclockwise: 90 runs bottom to top in `rect`
    inverse: bool = False  # white letters on a black bar, as a newsletter's imprint
    # The shade's dots: radius in points (0.31 inks a third of the area, 0.45 two thirds) and grey (0 black; grey
    # dots stand for a scan that blurs the screen)
    dots: tuple[float, float] = (0.31, 0.0)
    tint: float | None = None  # a flat grey (0 black, 1 white) under the text, as a tinted box
    font: str = "tiro"  # the typeface (pdfs.czech_font_buffer): "tiro" Times-like, "helv" a sans serif

    @property
    def words(self) -> list[str]:
        return self.text.split()


@dataclass(frozen=True)
class Rule:
    """A thin printed line from (x0, y) to (x1, y), as under a table's column headings."""
    key: str
    rect: tuple[float, float, float, float]  # x0, y, x1, y
    text: str = ""
    width: float = 0.8

    @property
    def words(self) -> list[str]:
        return []


@dataclass(frozen=True)
class Sketch:
    """A slanted line of text running out of a drawing, as a handwritten greeting from an illustration: a crossed
    square as high as `rect` on its left, the text after it on the bottom edge of `rect`, every letter joined to
    the drawing by a stroke along the baseline. The drawing and the line are one piece of ink, and recognition
    reads its words with little confidence."""
    key: str
    rect: tuple[float, float, float, float]
    text: str
    size: float = 12
    slant: float = 0.6

    @property
    def words(self) -> list[str]:
        return self.text.split()


@dataclass(frozen=True)
class Shadow:
    """A grey area without text darkening from `start` at its top and left edges to `end` over `ramp` points, then
    even: a soft shadow, as a fold's."""
    key: str
    rect: tuple[float, float, float, float]
    start: float = 0.75
    end: float = 0.15
    ramp: float = 3.0
    text: str = ""

    @property
    def words(self) -> list[str]:
        return []


def _shadow(page: pymupdf.Page, item: Shadow) -> None:
    x0, y0, x1, y1 = item.rect
    steps = 12
    for k in range(steps + 1):
        inset = item.ramp * k / steps
        grey = item.start + (item.end - item.start) * min(1.0, (k + 0.5) / steps)
        page.draw_rect((x0 + inset, y0 + inset, x1, y1), color=None, fill=(grey,) * 3)


def _sketch(page: pymupdf.Page, item: Sketch, font: pymupdf.Font) -> None:
    x0, y0, _, base = item.rect
    side = base - y0
    page.draw_rect((x0, y0, x0 + side, base), color=(0, 0, 0), width=1.0)
    page.draw_line((x0, y0), (x0 + side, base), color=(0, 0, 0), width=1.0)
    page.draw_line((x0 + side, y0), (x0, base), color=(0, 0, 0), width=1.0)
    start = pymupdf.Point(x0 + side + 2, base)
    writer = pymupdf.TextWriter(page.rect)
    writer.append(start, item.text, font=font, fontsize=item.size)
    end = writer.last_point.x
    assert end <= item.rect[2], f"{item.key} does not fit its box"
    writer.write_text(page, morph=(start, pymupdf.Matrix(1, 0, -item.slant, 1, 0, 0)))
    page.draw_line((x0 + side, base - 0.3), (end, base - 0.3), color=(0, 0, 0), width=1.0)


def printed_pdf(path: Path, pages: list[list[Print | Rule | Sketch]], *, size=(420, 595), dpi: int = 300) -> Path:
    """A scan PDF: every page one grey raster image of the printed items, no text layer."""
    output = pymupdf.open()
    for items in pages:
        with pymupdf.open() as printed:
            image = _printed(printed, items, size).get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        scanned = output.new_page(width=size[0], height=size[1])
        scanned.insert_image(scanned.rect, stream=image.tobytes("png"), keep_proportion=False)
    output.save(path)
    return path


def printed_layout_words(items: list[Print | Rule | Sketch], *, size=(420, 595)) -> list[tuple[str, tuple]]:
    """Every printed word of one page of printed_pdf with its box in source page coordinates: the ground truth."""
    with pymupdf.open() as printed:
        return [(word[4], tuple(word[:4])) for word in _printed(printed, items, size).get_text("words")]


def _printed(document: pymupdf.Document, items: list[Print | Rule | Sketch], size) -> pymupdf.Page:
    font = pymupdf.Font(fontbuffer=czech_font_buffer())
    page = document.new_page(width=size[0], height=size[1])
    for item in items:
        if isinstance(item, Rule):
            page.draw_line(item.rect[:2], item.rect[2:], color=(0, 0, 0), width=item.width)
            continue
        if isinstance(item, Sketch):
            _sketch(page, item, font)
            continue
        if isinstance(item, Shadow):
            _shadow(page, item)
            continue
        writer = pymupdf.TextWriter(page.rect)
        rect = pymupdf.Rect(item.rect)
        if item.frame:
            page.draw_rect(rect + (-5, -5, 5, 5), color=(0, 0, 0), width=1.2)
        if item.tint is not None:
            page.draw_rect(rect + (-5, -5, 5, 5), color=None, fill=(item.tint,) * 3)
        if item.shade:
            _halftone(page, rect + (-5, -5, 5, 5), *item.dots)
        if item.inverse:
            page.draw_rect(rect + (-6, -6, 6, 6), color=None, fill=(0, 0, 0))
        centre = (rect.tl + rect.br) / 2
        upright = rect if item.turn % 180 == 0 else pymupdf.Rect(
            centre.x - rect.height / 2, centre.y - rect.width / 2, centre.x + rect.height / 2,
            centre.y + rect.width / 2)
        face = font if item.font == "tiro" else pymupdf.Font(fontbuffer=czech_font_buffer(item.font))
        overflow = writer.fill_textbox(upright, item.text, font=face, fontsize=item.size)
        assert not overflow, f"{item.key} does not fit its box"
        writer.write_text(page, morph=(centre, pymupdf.Matrix(item.turn)) if item.turn else None,
                          color=(1, 1, 1) if item.inverse else None)
    return page


def _halftone(page: pymupdf.Page, rect: pymupdf.Rect, radius: float = 0.31, grey: float = 0.0,
              pitch: float = 0.95) -> None:
    """A screened grey area: a grid of dots, as a printer prints grey (75 lines per inch)."""
    shape = page.new_shape()
    y = rect.y0
    while y < rect.y1:
        x = rect.x0
        while x < rect.x1:
            shape.draw_circle((x, y), radius)
            x += pitch
        y += pitch
    shape.finish(color=None, fill=(grey, grey, grey))
    shape.commit()


# Two columns with two articles that cross: article A starts in the left column and continues at the top
# of the right one, article B starts lower in the left column and continues below A in the right one. A
# person reads A (heading, left, right) and then B; a column-by-column order mixes them.
LEFT, RIGHT = (36, 198), (222, 384)
CROSSING = [
    Print("A-head", (LEFT[0], 40, LEFT[1], 64), "Oprava školy", size=17),
    Print("A1", (LEFT[0], 72, LEFT[1], 290),
          "Obecní zastupitelstvo schválilo na svém zasedání rozpočet na příští rok. Největší část peněz "
          "půjde na opravu školy a chodníků v centru obce. Starosta poděkoval všem občanům, kteří se "
          "zúčastnili veřejného projednání."),
    Print("B-head", (LEFT[0], 320, LEFT[1], 344), "Nové knihy", size=17),
    Print("B1", (LEFT[0], 352, LEFT[1], 560),
          "Knihovna rozšiřuje otevírací dobu a nabízí čtenářům nové tituly pro děti i dospělé. Ve čtvrtek "
          "proběhne beseda s místním kronikářem o historii hornictví v našem kraji."),
    Print("A2", (RIGHT[0], 40, RIGHT[1], 290),
          "Stavební práce začnou hned po skončení školního roku a potrvají celé prázdniny. Žáci se do "
          "opravených tříd vrátí v září, kdy bude hotová i nová jídelna."),
    Print("B2", (RIGHT[0], 320, RIGHT[1], 560),
          "Čtenáři mohou nové knihy rezervovat také telefonicky. Hasiči zvou na tradiční pouť, kde nebude "
          "chybět hudba ani výborné občerstvení."),
]
CROSSING_READING = ["A-head", "A1", "A2", "B-head", "B1", "B2"]
CROSSING_COLUMNS = ["A-head", "A1", "B-head", "B1", "A2", "B2"]

# Two pages with every kind of block: running header and footer, an article with a caption, an ad, an
# article that continues on the next page, and on page 2 its continuation, another article and a table.
RULES = [
    [
        Print("header-1", (36, 16, 250, 28), "Rychvaldský zpravodaj květen 2000", size=9),
        Print("C-head", (LEFT[0], 44, LEFT[1], 68), "Hasiči slavili", size=17),
        Print("C1", (LEFT[0], 76, LEFT[1], 370),
              "Sbor dobrovolných hasičů oslavil sto let od svého založení. Na slavnosti vystoupila "
              "dechová hudba a děti předvedly ukázku hašení malého požáru."),
        # The picture above the caption is left blank: only its caption is printed.
        Print("caption-1", (RIGHT[0], 150, RIGHT[1], 176), "Obr. 1: Nová cisterna před zbrojnicí", size=8),
        Print("E1", (RIGHT[0], 200, RIGHT[1], 370),
              "Zastupitelé projednali také plán na rozšíření hřbitova. Pozemek za kostelem obec koupí od "
              "místního zemědělského družstva a práce na oplocení"),
        Print("ad-1", (LEFT[0] + 10, 410, RIGHT[1] - 10, 460),
              "Prodám garáž v centru obce, cena dohodou. Volejte večer na telefon 603 123 456.", frame=True),
        Print("footer-1", (190, 570, 240, 582), "strana 1", size=9),
    ],
    [
        Print("header-2", (36, 16, 250, 28), "Rychvaldský zpravodaj květen 2000", size=9),
        Print("E2", (LEFT[0], 44, LEFT[1], 200),
              "začnou ještě letos na podzim. Nové hroby budou připraveny nejpozději na jaře příštího roku."),
        Print("F-head", (LEFT[0], 240, LEFT[1], 264), "Turnaj v kopané", size=17),
        Print("F1", (LEFT[0], 272, LEFT[1], 500),
              "Fotbalisté odehráli jarní turnaj na hřišti u nádraží. Domácí tým skončil na prvním místě "
              "a postoupil do krajského kola."),
        Print("T-r1", (RIGHT[0], 60, RIGHT[0] + 70, 76), "Družstvo"),
        Print("T-r1b", (RIGHT[0] + 90, 60, RIGHT[0] + 150, 76), "Body"),
        Print("T-r2", (RIGHT[0], 82, RIGHT[0] + 70, 98), "Sokol"),
        Print("T-r2b", (RIGHT[0] + 90, 82, RIGHT[0] + 150, 98), "21"),
        Print("T-r3", (RIGHT[0], 104, RIGHT[0] + 70, 120), "Baník"),
        Print("T-r3b", (RIGHT[0] + 90, 104, RIGHT[0] + 150, 120), "18"),
        Print("T-r4", (RIGHT[0], 126, RIGHT[0] + 70, 142), "Slavoj"),
        Print("T-r4b", (RIGHT[0] + 90, 126, RIGHT[0] + 150, 142), "15"),
        Print("footer-2", (190, 570, 240, 582), "strana 2", size=9),
    ],
]
TABLE_ROWS = [["Družstvo", "Body"], ["Sokol", "21"], ["Baník", "18"], ["Slavoj", "15"]]
