"""What counts as a whole PNG: tools/png_file.py.

A picture goes out once and may never change, so one that no mail client can
show would take its name for good. The check therefore reads the picture
itself, not only the checksums around it: a file of nothing but well-formed
chunks can still hold no picture at all.
"""
import importlib.util
import zlib

import pytest

from tests.feed_packs import png, png_header, png_of, tool

CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16),
          6: (8, 16)}
KINDS = [(depth, colour) for colour, depths in DEPTHS.items()
         for depth in depths]
# The seven passes of an interlaced picture: first column, first row, and
# the steps between.
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
ROW = b"\0" + bytes(9)          # three pixels of three bytes
PALETTE = (b"PLTE", bytes(6))


def rows(width, height, bits):
    return (b"\0" + bytes((width * bits + 7) // 8)) * height


def picture(width, height, depth, colour, interlaced):
    bits = depth * CHANNELS[colour]
    passes = [(len(range(x, width, dx)), len(range(y, height, dy)))
              for x, y, dx, dy in ADAM7] if interlaced else [(width, height)]
    data = b"".join(rows(w, h, bits) for w, h in passes if w and h)
    return png_of(png_header(width, height, depth, colour, 0, 0, interlaced),
                  *([PALETTE] if colour == 3 else []),
                  (b"IDAT", zlib.compress(data)))


def three_by_two(data, *header):
    return png_of(png_header(3, 2, *header), (b"IDAT", data))


GOOD = zlib.compress(ROW * 2)

BROKEN = {
    "no width": png_of(png_header(0, 2), (b"IDAT", zlib.compress(b"\0\0"))),
    "no height": png_of(png_header(3, 0), (b"IDAT", zlib.compress(b""))),
    "wider than a PNG can be": png_of(png_header(2 ** 31, 1),
                                      (b"IDAT", GOOD)),
    "far too many pixels": png_of(png_header(2 ** 30, 2 ** 30),
                                  (b"IDAT", GOOD)),
    "no picture data": three_by_two(b""),
    "data that is not compressed": three_by_two(ROW * 2),
    "data cut short": three_by_two(GOOD[:-5]),
    "a row missing": three_by_two(zlib.compress(ROW)),
    "half a row missing": three_by_two(zlib.compress((ROW * 2)[:-4])),
    "a row too many": three_by_two(zlib.compress(ROW * 3)),
    "a row filter there is not": three_by_two(
        zlib.compress(ROW + b"\5" + bytes(9))),
    "a depth there is not": three_by_two(GOOD, 3, 2, 0, 0, 0),
    "a depth not for this colour": three_by_two(GOOD, 4, 2, 0, 0, 0),
    "a colour type there is not": three_by_two(GOOD, 8, 5, 0, 0, 0),
    "another compression": three_by_two(GOOD, 8, 2, 1, 0, 0),
    "another filter method": three_by_two(GOOD, 8, 2, 0, 1, 0),
    "another interlacing": three_by_two(GOOD, 8, 2, 0, 0, 2),
    "a header too long": png_of((b"IHDR", png_header(3, 2)[1] + b"\0"),
                                (b"IDAT", GOOD)),
    "a header too short": png_of((b"IHDR", png_header(3, 2)[1][:-1]),
                                 (b"IDAT", GOOD)),
    "two headers": png_of(png_header(3, 2), png_header(3, 2),
                          (b"IDAT", GOOD)),
    "no header": png_of((b"IDAT", GOOD)),
    "no palette": png_of(png_header(3, 2, 8, 3),
                         (b"IDAT", zlib.compress(rows(3, 2, 8)))),
    "an empty palette": png_of(png_header(3, 2, 8, 3), (b"PLTE", b""),
                               (b"IDAT", zlib.compress(rows(3, 2, 8)))),
    "a palette after the picture": png_of(
        png_header(3, 2, 8, 3), (b"IDAT", zlib.compress(rows(3, 2, 8))),
        PALETTE),
    "picture data in two places": png_of(
        png_header(3, 2), (b"IDAT", GOOD[:5]), (b"tEXt", b"a\0b"),
        (b"IDAT", GOOD[5:])),
    "a needed chunk nobody knows": png_of(
        png_header(3, 2), (b"ABCD", b""), (b"IDAT", GOOD)),
    "something inside the end": png_of(png_header(3, 2), (b"IDAT", GOOD),
                                       end=b"<script>"),
}


@pytest.fixture(scope="module")
def problem():
    return tool("png_file").problem


@pytest.mark.parametrize("interlaced", [0, 1])
@pytest.mark.parametrize("depth, colour", KINDS)
@pytest.mark.parametrize("size", [(1, 1), (3, 2), (13, 9)])
def test_every_kind_of_png_is_taken(problem, size, depth, colour, interlaced):
    assert problem(picture(*size, depth, colour, interlaced)) is None


def test_picture_data_may_come_in_parts(problem):
    assert problem(png_of(
        png_header(3, 2), (b"tEXt", b"a\0b"), (b"IDAT", GOOD[:5]),
        (b"IDAT", b""), (b"IDAT", GOOD[5:]), (b"tIME", bytes(7)))) is None


@pytest.mark.parametrize("body", BROKEN.values(), ids=BROKEN)
def test_what_holds_no_whole_picture_is_not(problem, body):
    assert isinstance(problem(body), str)


@pytest.mark.parametrize("body, said", [
    (b"", "not a PNG"), (b"\xff\xd8\xff\xe0", "not a PNG"),
    (png()[:-20], "cut short"), (png() + b"notes", "after its end"),
    (png()[:60] + b"\0\0\0" + png()[63:], "damaged")])
def test_it_says_what_is_wrong(problem, body, said):
    assert said in problem(body)


@pytest.mark.e2e
@pytest.mark.skipif(importlib.util.find_spec("playwright") is None,
                    reason="only the browser job installs Playwright")
def test_a_browser_shows_every_picture_it_takes(problem):
    from playwright.sync_api import sync_playwright

    taken = [picture(13, 9, *kind, interlaced)
             for kind in KINDS for interlaced in (0, 1)]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            widths = page.evaluate("""async (files) => Promise.all(
                files.map(async (bytes) => (await createImageBitmap(
                    new Blob([new Uint8Array(bytes)], {type: "image/png"})
                )).width))""", [list(body) for body in taken])
        finally:
            browser.close()
    assert widths == [13] * len(taken)
