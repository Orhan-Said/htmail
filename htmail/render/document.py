"""The document: schema, validation, and the page shell around the blocks."""
import html as _html
from collections.abc import Iterator

from htmail.render.blocks import BlockError, render_block, validate_block
from htmail.render.theme import ThemeError, font_stack, validate_theme
from htmail.shown import shown

SCHEMA_VERSION = 1
ZONES = ("header", "body", "footer")
MAX_BLOCKS = 200
# Per-field caps bound each string but not their sum: 200 blocks of 20,000
# characters is four million, and scanning that took eleven seconds. A real
# email is a small fraction of this.
MAX_DOCUMENT_CHARS = 400_000
MAX_SUBJECT = 998   # RFC 5322 line limit; anything near it is already absurd
MAX_PRESET_ID = 160
_TOP_LEVEL = {"version", "subject", "preset", "theme", *ZONES}


class DocumentError(ValueError):
    def __init__(self, message: str, path: str | None = None):
        super().__init__(message)
        self.path = path


def _text_size(block) -> int:
    """Every character of text in a raw block, however deeply it is nested.

    Summing only the block's own string values counted `text` but not `items`
    or the label and href of each entry in `links`, because those live inside
    lists. One `list` block at its documented caps -- 200 items of 20,000
    characters -- is four million characters, ten times the whole-document
    limit, and it was accepted: the same four million rejected instantly as
    paragraphs took 27.8 seconds to validate as list items.

    Walked with an explicit stack rather than recursion so a deeply nested
    body cannot exhaust the interpreter's.
    """
    total, stack = 0, [block]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            total += len(value)
            if total > MAX_DOCUMENT_CHARS:
                return total       # over the cap; no reason to keep counting
        elif isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return total


def empty_document() -> dict:
    return validate_document({
        "version": SCHEMA_VERSION,
        "subject": "",
        "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": []},
        "footer": {"blocks": []},
    })


def validate_document(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise DocumentError(f"expected an object, got {shown(raw)}")

    unknown = set(raw) - _TOP_LEVEL
    if unknown:
        key = min(unknown)
        raise DocumentError(f"unknown top-level key {shown(key)}", key)

    if raw.get("version") != SCHEMA_VERSION:
        raise DocumentError(
            f"unsupported document version {shown(raw.get('version'))}; "
            f"this build understands version {SCHEMA_VERSION}", "version")

    subject = raw.get("subject", "")
    if not isinstance(subject, str):
        raise DocumentError(f"subject must be a string, got {shown(subject)}",
                            "subject")
    if len(subject) > MAX_SUBJECT:
        raise DocumentError(
            f"subject is {len(subject):,} characters, over the "
            f"{MAX_SUBJECT} limit", "subject")

    preset = raw.get("preset", "")
    if not isinstance(preset, str):
        raise DocumentError(f"preset must be a string, got {shown(preset)}",
                            "preset")
    # A namespaced slug such as "builtin:newsletter". It is not block text, so
    # the aggregate character cap never counted it.
    if len(preset) > MAX_PRESET_ID:
        raise DocumentError(
            f"preset id is {len(preset):,} characters, over the "
            f"{MAX_PRESET_ID} limit", "preset")

    try:
        theme = validate_theme(raw.get("theme"))
    except ThemeError as exc:
        raise DocumentError(str(exc), exc.field) from exc

    doc = {"version": SCHEMA_VERSION, "subject": subject, "preset": preset,
           "theme": theme}
    seen_ids: set[str] = set()
    total_blocks = 0
    total_chars = 0

    for zone in ZONES:
        zone_raw = raw.get(zone, {"blocks": []})
        if zone_raw is None:
            zone_raw = {"blocks": []}
        # Not `or {...}`: that silently accepted 0, "" and [] as an empty zone
        # instead of telling the caller their document was malformed.
        if not isinstance(zone_raw, dict):
            raise DocumentError(
                f"{zone} must be an object, got {type(zone_raw).__name__}",
                zone)
        blocks_raw = zone_raw.get("blocks", [])
        if not isinstance(blocks_raw, list):
            raise DocumentError(f"{zone}.blocks must be a list",
                                f"{zone}.blocks")
        total_chars += sum(_text_size(b) for b in blocks_raw
                           if isinstance(b, dict))
        if total_chars > MAX_DOCUMENT_CHARS:
            raise DocumentError(
                f"the document holds more than {MAX_DOCUMENT_CHARS:,} "
                "characters of text", f"{zone}.blocks")
        total_blocks += len(blocks_raw)
        if total_blocks > MAX_BLOCKS:
            raise DocumentError(
                f"the document has more than {MAX_BLOCKS} blocks",
                f"{zone}.blocks")
        blocks = []
        for i, block_raw in enumerate(blocks_raw):
            path = f"{zone}.blocks[{i}]"
            try:
                block = validate_block(block_raw, path)
            except BlockError as exc:
                raise DocumentError(str(exc), exc.path) from exc
            if block["id"] in seen_ids:
                raise DocumentError(
                    f"duplicate block id {shown(block['id'])}", f"{path}.id")
            seen_ids.add(block["id"])
            blocks.append(block)
        doc[zone] = {"blocks": blocks}

    return doc


def iter_blocks(doc: dict) -> Iterator[tuple[str, dict]]:
    for zone in ZONES:
        for block in doc[zone]["blocks"]:
            yield zone, block


def _preheader(doc: dict) -> str:
    """First readable text, shown as the inbox preview line."""
    for _, block in iter_blocks(doc):
        for field in ("text", "label"):
            value = block.get(field)
            if value:
                return value[:140]
    return ""


def render_document(doc: dict) -> str:
    theme = doc["theme"]
    rows = "".join(
        render_block(block, theme, zone=zone) for zone, block in iter_blocks(doc)
    )
    title = _html.escape(doc["subject"], quote=True)
    preheader = _html.escape(_preheader(doc), quote=True)

    return (
        '<!DOCTYPE html>\n'
        '<html lang="en"><head>'
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="x-apple-disable-message-reformatting">'
        f'<title>{title}</title>'
        '<style>'
        '@media only screen and (max-width:600px){'
        '.htmail-shell{width:100% !important;}'
        '.htmail-shell td{padding-left:20px !important;'
        'padding-right:20px !important;}'
        '}'
        '</style>'
        '</head>'
        f'<body style="margin:0;padding:0;background-color:{theme["canvas"]};'
        f'font-family:{font_stack(theme)};">'
        f'<div style="display:none;font-size:0;line-height:0;max-height:0;'
        f'overflow:hidden;opacity:0;">{preheader}</div>'
        f'<table role="presentation" width="100%" cellpadding="0" '
        f'cellspacing="0" border="0" '
        f'style="background-color:{theme["canvas"]};">'
        f'<tr><td align="center" style="padding:24px 12px;">'
        f'<table role="presentation" class="htmail-shell" '
        f'width="{theme["width"]}" cellpadding="0" cellspacing="0" border="0" '
        f'style="width:{theme["width"]}px;max-width:100%;'
        f'background-color:{theme["bg"]};border-radius:8px;">'
        f'{rows}'
        '</table></td></tr></table></body></html>'
    )
