"""Whether a file is a whole PNG that holds a picture.

Well-formed chunks are not enough. A file can have every checksum right and
still be 0 pixels wide, or hold half its rows, and no mail client would show
it. So this unpacks the picture and counts. Standard library only: the
release check runs before anything is installed.
"""
import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}       # by colour type
DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16),
          6: (8, 16)}
PALETTE_TYPE = 3
# The seven passes of an interlaced picture: first column, first row, and
# the steps between.
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
FILTERS = bytes(range(5))       # what a row may start with
# Unpacking takes memory for all of it. The feed's largest has 1.5 million.
MOST_PIXELS = 50_000_000


class _Bad(Exception):
    """What is wrong with the file."""


def _chunks(body: bytes) -> list[tuple[bytes, bytes]]:
    """Every (kind, data), through to IEND and with nothing after it."""
    if not body.startswith(SIGNATURE):
        raise _Bad("is not a PNG")
    found, at = [], len(SIGNATURE)
    while at + 12 <= len(body):
        end = at + 8 + int.from_bytes(body[at:at + 4], "big")
        if end + 4 > len(body):
            break
        if body[end:end + 4] != zlib.crc32(body[at + 4:end]).to_bytes(4, "big"):
            raise _Bad("is damaged")
        found.append((body[at + 4:at + 8], body[at + 8:end]))
        at = end + 4
        if found[-1][0] == b"IEND":
            if at != len(body) or found[-1][1]:
                raise _Bad("has something in or after its end")
            return found
    raise _Bad("is cut short")


def _rows(header: bytes) -> tuple[int, list[tuple[int, int]]]:
    """The colour type, and (bytes in a row, rows) for each pass."""
    if len(header) != 13:
        raise _Bad("has a header of the wrong length")
    width, height, depth, colour, compression, filtering, interlacing = \
        struct.unpack(">IIBBBBB", header)
    if (depth not in DEPTHS.get(colour, ()) or compression or filtering
            or interlacing > 1):
        raise _Bad("is of a kind that PNG does not have")
    if not 0 < width * height <= MOST_PIXELS:
        raise _Bad(f"is {width} by {height} pixels, which no email can show")
    passes = [(len(range(x, width, across)), len(range(y, height, down)))
              for x, y, across, down in ADAM7] if interlacing \
        else [(width, height)]
    bits = depth * CHANNELS[colour]
    return colour, [(1 + (w * bits + 7) // 8, h) for w, h in passes if w and h]


def _check_order(kinds: list[bytes], colour: int) -> None:
    if kinds.count(b"IHDR") != 1 or b"IDAT" not in kinds:
        raise _Bad("holds no whole picture")
    first = kinds.index(b"IDAT")
    together = kinds[first:first + kinds.count(b"IDAT")]
    if set(together) != {b"IDAT"}:
        raise _Bad("has its picture in two places")
    if colour == PALETTE_TYPE and b"PLTE" not in kinds[:first]:
        raise _Bad("has no palette")
    # A capital first letter means it cannot be shown without this chunk.
    unknown = [kind for kind in kinds if kind[:1].isupper()
               and kind not in (b"IHDR", b"PLTE", b"IDAT", b"IEND")]
    if unknown:
        raise _Bad("needs something that PNG does not have")


def _check_picture(packed: bytes, rows: list[tuple[int, int]]) -> None:
    size = sum(length * count for length, count in rows)
    unpacking = zlib.decompressobj()
    try:
        # One byte more than there should be, to see whether there is more.
        picture = unpacking.decompress(packed, size + 1)
    except zlib.error:
        raise _Bad("holds no whole picture") from None
    if len(picture) != size or not unpacking.eof:
        raise _Bad("holds no whole picture")
    at = 0
    for length, count in rows:
        end = at + length * count
        if picture[at:end:length].strip(FILTERS):
            raise _Bad("holds no whole picture")
        at = end


def problem(body: bytes) -> str | None:
    """What is wrong with a PNG file, to follow its name, or None."""
    try:
        chunks = _chunks(body)
        kinds = [kind for kind, _ in chunks]
        if kinds[0] != b"IHDR":
            raise _Bad("does not start with a header")
        colour, rows = _rows(chunks[0][1])
        _check_order(kinds, colour)
        for kind, data in chunks:
            if kind == b"PLTE" and (len(data) % 3 or not 3 <= len(data) <= 768):
                raise _Bad("has a broken palette")
        _check_picture(
            b"".join(data for kind, data in chunks if kind == b"IDAT"), rows)
    except _Bad as exc:
        return str(exc)
    return None
