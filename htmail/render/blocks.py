"""The twelve element types: validation and rendering."""
import html as _html
import re

from htmail.render.inline import (
    IMAGE_SCHEMES,
    LINK_SCHEMES,
    InvalidURL,
    link_urls,
    render_inline,
    validate_url,
)
from htmail.render.theme import font_stack
from htmail.shown import shown

REQUIRED = object()

ALIGNMENTS = ("left", "center")
NETWORKS = ("github", "linkedin", "x", "mastodon", "instagram",
            "youtube", "bluesky", "website")

MIN_SPACER, MAX_SPACER = 8, 96

# A bare address. Deliberately excludes "?", "&" and whitespace: the value is
# interpolated into mailto:, where "a@b.com?bcc=attacker@evil.com" becomes a
# link that silently blind-copies whoever the preset author chose.
ADDRESS = re.compile(r"\A[^@\s?&<>\"\',;:]+@[^@\s?&<>\"\',;:]+\.[A-Za-z]{2,}\Z")

# Nothing capped any string before, so a preset could carry a 500KB paragraph.
# These are far above any real email and far below anything that hurts.
MAX_TEXT = 20_000
MAX_SHORT = 500
MAX_ITEMS = 200
MAX_LINKS = 50
MAX_ID = 128
MAX_URL_FIELD = 2048
SHORT_FIELDS = frozenset({"label", "cite", "alt", "name", "title", "company",
                          "email", "phone"})


class BlockError(ValueError):
    def __init__(self, message: str, path: str):
        super().__init__(message)
        self.path = path


# name -> tuple of (field, kind, default)
SPECS = {
    "heading":    (("text", "str", REQUIRED),
                   ("level", "level", 1),
                   ("align", "align", "left")),
    "paragraph":  (("text", "str", REQUIRED),
                   ("align", "align", "left")),
    "button":     (("label", "str", REQUIRED),
                   ("href", "link", REQUIRED),
                   ("align", "align", "center")),
    "image":      (("src", "image", REQUIRED),
                   ("alt", "str", ""),
                   ("width", "width", 0),
                   ("href", "link_optional", "")),
    "divider":    (("style", "divider_style", "solid"),
                   ("spacing", "spacing", "md")),
    "list":       (("items", "str_list", REQUIRED),
                   ("ordered", "bool", False)),
    "quote":      (("text", "str", REQUIRED),
                   ("cite", "str", "")),
    "signature":  (("name", "str", REQUIRED),
                   ("title", "str", ""),
                   ("company", "str", ""),
                   ("email", "address", ""),
                   ("phone", "str", ""),
                   ("url", "link_optional", "")),
    "social":     (("links", "social_links", REQUIRED),),
    "spacer":     (("height", "spacer_height", 24),),
    "linkrow":    (("links", "labelled_links", REQUIRED),),
    "smallprint": (("text", "str", REQUIRED),),
}

BLOCK_TYPES = tuple(SPECS)


def _check_inline_links(text: str, path: str) -> None:
    """A [label](url) link hides inside a text field, where field-level href
    checking never looks. Validated here so a hostile URL is refused at the
    door rather than at render time."""
    for url in link_urls(text):
        try:
            validate_url(url, schemes=LINK_SCHEMES)
        except InvalidURL as exc:
            raise BlockError(str(exc), path) from exc


def _check(kind, value, path):
    """Return the normalized value or raise BlockError at `path`."""
    if kind == "str":
        if not isinstance(value, str):
            raise BlockError(f"expected a string, got {shown(value)}", path)
        field = path.rsplit(".", 1)[-1]
        cap = MAX_SHORT if field in SHORT_FIELDS else MAX_TEXT
        if len(value) > cap:
            raise BlockError(
                f"is {len(value):,} characters, over the {cap:,} limit", path)
        _check_inline_links(value, path)
        return value
    if kind == "address":
        if not isinstance(value, str):
            raise BlockError(
                f"expected an email address, got {shown(value)}", path)
        if value == "":
            return value
        if len(value) > MAX_SHORT or not ADDRESS.match(value):
            raise BlockError(
                f"{shown(value)} is not a plain email address; mailto "
                "parameters are not allowed here", path)
        return value
    if kind == "bool":
        if not isinstance(value, bool):
            raise BlockError(
                f"expected true or false, got {shown(value)}", path)
        return value
    if kind == "url_list":
        raise AssertionError("unreachable")
    if kind == "level":
        if value not in (1, 2):
            raise BlockError(f"level must be 1 or 2, got {shown(value)}", path)
        return value
    if kind == "align":
        if value not in ALIGNMENTS:
            raise BlockError(
                f"align must be left or center, got {shown(value)}", path)
        return value
    if kind == "divider_style":
        if value not in ("solid", "dashed"):
            raise BlockError(
                f"style must be solid or dashed, got {shown(value)}", path)
        return value
    if kind == "spacing":
        if value not in ("sm", "md", "lg"):
            raise BlockError(
                f"spacing must be sm, md or lg, got {shown(value)}", path)
        return value
    if kind == "width":
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise BlockError(
                "width must be a non-negative integer, got "
                f"{shown(value)}", path)
        return value
    if kind == "spacer_height":
        ok = isinstance(value, int) and not isinstance(value, bool)
        if not ok or not MIN_SPACER <= value <= MAX_SPACER:
            raise BlockError(
                f"height must be an integer between {MIN_SPACER} and "
                f"{MAX_SPACER}, got {shown(value)}", path)
        return value
    if kind in ("link", "link_optional", "image"):
        if not isinstance(value, str):
            raise BlockError(
                f"expected a URL string, got {shown(value)}", path)
        if kind == "link_optional" and value == "":
            return value
        if len(value) > MAX_URL_FIELD:
            raise BlockError(
                f"is {len(value):,} characters, over the {MAX_URL_FIELD:,} "
                "limit for a URL", path)
        schemes = IMAGE_SCHEMES if kind == "image" else LINK_SCHEMES
        try:
            return validate_url(value, schemes=schemes)
        except InvalidURL as exc:
            raise BlockError(str(exc), path) from exc
    if kind == "str_list":
        if not isinstance(value, list):
            raise BlockError(f"expected a list, got {shown(value)}", path)
        if len(value) > MAX_ITEMS:
            raise BlockError(
                f"has {len(value)} items, over the {MAX_ITEMS} limit", path)
        for i, item in enumerate(value):
            if not isinstance(item, str):
                raise BlockError(
                    f"expected a string, got {shown(item)}", f"{path}[{i}]")
            if len(item) > MAX_TEXT:
                raise BlockError(
                    f"is {len(item):,} characters, over the {MAX_TEXT:,} "
                    "limit", f"{path}[{i}]")
            _check_inline_links(item, f"{path}[{i}]")
        return list(value)
    if kind in ("social_links", "labelled_links"):
        if not isinstance(value, list):
            raise BlockError(f"expected a list, got {shown(value)}", path)
        if len(value) > MAX_LINKS:
            raise BlockError(
                f"has {len(value)} links, over the {MAX_LINKS} limit", path)
        key = "network" if kind == "social_links" else "label"
        out = []
        for i, item in enumerate(value):
            if not isinstance(item, dict):
                raise BlockError(
                    f"expected an object, got {shown(item)}", f"{path}[{i}]")
            name = item.get(key)
            if kind == "social_links" and name not in NETWORKS:
                raise BlockError(
                    f"network must be one of {', '.join(NETWORKS)}, "
                    f"got {shown(name)}", f"{path}[{i}].{key}")
            if kind == "labelled_links":
                if not isinstance(name, str):
                    raise BlockError(
                        f"expected a string, got {shown(name)}",
                        f"{path}[{i}].{key}")
                if len(name) > MAX_SHORT:
                    raise BlockError(
                        f"is {len(name):,} characters, over the {MAX_SHORT} "
                        "limit", f"{path}[{i}].{key}")
            href = _check("link", item.get("href", ""), f"{path}[{i}].href")
            out.append({key: name, "href": href})
        return out
    raise AssertionError(f"unhandled kind {shown(kind)}")


def validate_block(raw: dict, path: str) -> dict:
    if not isinstance(raw, dict):
        raise BlockError(f"expected an object, got {shown(raw)}", path)

    block_id = raw.get("id")
    if not isinstance(block_id, str) or not block_id:
        raise BlockError("every block needs a non-empty id", f"{path}.id")
    if len(block_id) > MAX_ID:
        raise BlockError(
            f"is {len(block_id):,} characters, over the {MAX_ID} limit",
            f"{path}.id")

    kind = raw.get("type")
    if kind not in SPECS:
        raise BlockError(
            f"unknown block type {shown(kind)}; expected one of "
            f"{', '.join(BLOCK_TYPES)}", f"{path}.type")

    known = {"id", "type"} | {f for f, _, _ in SPECS[kind]}
    unknown = set(raw) - known
    if unknown:
        field = min(unknown)
        raise BlockError(
            f"unknown field {shown(field)} on a {kind} block",
            f"{path}.{field}")

    block = {"id": block_id, "type": kind}
    for field, field_kind, default in SPECS[kind]:
        if field not in raw:
            if default is REQUIRED:
                raise BlockError(
                    f"a {kind} block needs {shown(field)}", f"{path}.{field}")
            block[field] = default
            continue
        block[field] = _check(field_kind, raw[field], f"{path}.{field}")
    return block


GUTTER = 32
SPACING_PX = {"sm": 8, "md": 20, "lg": 36}
NETWORK_LABELS = {
    "github": "GitHub", "linkedin": "LinkedIn", "x": "X",
    "mastodon": "Mastodon", "instagram": "Instagram", "youtube": "YouTube",
    "bluesky": "Bluesky", "website": "Website",
}


def _body_colour(theme, zone):
    return theme["muted"] if zone == "footer" else theme["text"]


def _base_size(zone):
    return 14 if zone == "footer" else 16


def _cell(content, theme, *, pad_top=0, pad_bottom=16, align="left", extra=""):
    return (
        f'<tr><td align="{align}" style="padding:{pad_top}px {GUTTER}px '
        f'{pad_bottom}px {GUTTER}px;text-align:{align};'
        f'font-family:{font_stack(theme)};{extra}">{content}</td></tr>'
    )


def _link_style(theme):
    return f'color:{theme["accent"]};text-decoration:underline'


def render_heading(block, theme, zone):
    size = 28 if block["level"] == 1 else 20
    text = _html.escape(block["text"], quote=True)
    style = (
        f'font-size:{size}px;line-height:1.3;font-weight:700;'
        f'color:{theme["text"]};'
    )
    return _cell(text, theme, pad_top=8, pad_bottom=12,
                 align=block["align"], extra=style)


def render_paragraph(block, theme, zone):
    text = render_inline(block["text"], link_style=_link_style(theme))
    style = (
        f'font-size:{_base_size(zone)}px;line-height:1.6;'
        f'color:{_body_colour(theme, zone)};'
    )
    return _cell(text, theme, align=block["align"], extra=style)


def render_button(block, theme, zone):
    label = _html.escape(block["label"], quote=True)
    href = _html.escape(block["href"], quote=True)
    button = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" '
        f'border="0" style="margin:0 auto;"><tr>'
        f'<td bgcolor="{theme["accent"]}" style="border-radius:6px;">'
        f'<a href="{href}" style="display:inline-block;padding:13px 26px;'
        f'font-family:{font_stack(theme)};font-size:16px;font-weight:600;'
        f'color:#ffffff;text-decoration:none;border-radius:6px;">'
        f'{label}</a></td></tr></table>'
    )
    return _cell(button, theme, pad_top=8, pad_bottom=20,
                 align=block["align"])


def render_image(block, theme, zone):
    src = _html.escape(block["src"], quote=True)
    alt = _html.escape(block["alt"], quote=True)
    width = f' width="{block["width"]}"' if block["width"] else ""
    img = (
        f'<img src="{src}" alt="{alt}"{width} style="display:block;border:0;'
        f'max-width:100%;height:auto;border-radius:4px;">'
    )
    if block["href"]:
        href = _html.escape(block["href"], quote=True)
        img = f'<a href="{href}">{img}</a>'
    return _cell(img, theme, pad_bottom=20)


def render_divider(block, theme, zone):
    pad = SPACING_PX[block["spacing"]]
    rule = (
        f'<div style="border-top:1px {block["style"]} #e5e7eb;'
        f'font-size:0;line-height:0;">&nbsp;</div>'
    )
    return _cell(rule, theme, pad_top=pad, pad_bottom=pad)


def render_list(block, theme, zone):
    tag = "ol" if block["ordered"] else "ul"
    items = "".join(
        f'<li style="margin:0 0 8px 0;">'
        f'{render_inline(item, link_style=_link_style(theme))}</li>'
        for item in block["items"]
    )
    style = (
        f'font-size:{_base_size(zone)}px;line-height:1.6;'
        f'color:{_body_colour(theme, zone)};'
    )
    body = f'<{tag} style="margin:0;padding-left:22px;{style}">{items}</{tag}>'
    return _cell(body, theme, extra=style)


def render_quote(block, theme, zone):
    text = render_inline(block["text"], link_style=_link_style(theme))
    cite = ""
    if block["cite"]:
        cited = _html.escape(block["cite"], quote=True)
        cite = (
            f'<div style="margin-top:8px;font-size:14px;font-style:normal;'
            f'color:{theme["muted"]};">&mdash; {cited}</div>'
        )
    body = (
        f'<div style="border-left:3px solid {theme["accent"]};'
        f'padding-left:16px;font-size:{_base_size(zone)}px;line-height:1.6;'
        f'font-style:italic;color:{_body_colour(theme, zone)};">'
        f'{text}{cite}</div>'
    )
    return _cell(body, theme, pad_top=4, pad_bottom=20)


def render_signature(block, theme, zone):
    lines = [
        (f'<div style="font-weight:600;color:{theme["text"]};">'
         f'{_html.escape(block["name"], quote=True)}</div>'),
    ]
    role = " &middot; ".join(
        _html.escape(block[f], quote=True)
        for f in ("title", "company") if block[f]
    )
    if role:
        lines.append(f'<div style="color:{theme["muted"]};">{role}</div>')
    if block["email"]:
        addr = _html.escape(block["email"], quote=True)
        lines.append(
            f'<div><a href="mailto:{addr}" style="{_link_style(theme)}">'
            f'{addr}</a></div>'
        )
    if block["phone"]:
        lines.append(
            f'<div style="color:{theme["muted"]};">'
            f'{_html.escape(block["phone"], quote=True)}</div>'
        )
    if block["url"]:
        url = _html.escape(block["url"], quote=True)
        lines.append(
            f'<div><a href="{url}" style="{_link_style(theme)}">{url}</a></div>'
        )
    body = f'<div style="font-size:14px;line-height:1.6;">{"".join(lines)}</div>'
    return _cell(body, theme, pad_top=12, pad_bottom=16)


def _link_list(pairs, theme, zone):
    joined = ' <span style="color:#d1d5db;">&middot;</span> '.join(
        f'<a href="{_html.escape(href, quote=True)}" '
        f'style="{_link_style(theme)}">{_html.escape(label, quote=True)}</a>'
        for label, href in pairs
    )
    style = f'font-size:{_base_size(zone)}px;line-height:1.6;'
    return _cell(joined, theme, extra=style)


def render_social(block, theme, zone):
    pairs = [(NETWORK_LABELS[l["network"]], l["href"]) for l in block["links"]]
    return _link_list(pairs, theme, zone)


def render_linkrow(block, theme, zone):
    pairs = [(l["label"], l["href"]) for l in block["links"]]
    return _link_list(pairs, theme, zone)


def render_spacer(block, theme, zone):
    return (
        f'<tr><td style="height:{block["height"]}px;font-size:0;'
        f'line-height:0;">&nbsp;</td></tr>'
    )


def render_smallprint(block, theme, zone):
    text = render_inline(block["text"], link_style=_link_style(theme))
    style = f'font-size:12px;line-height:1.5;color:{theme["muted"]};'
    return _cell(text, theme, pad_bottom=12, extra=style)


RENDERERS = {
    "heading": render_heading,
    "paragraph": render_paragraph,
    "button": render_button,
    "image": render_image,
    "divider": render_divider,
    "list": render_list,
    "quote": render_quote,
    "signature": render_signature,
    "social": render_social,
    "spacer": render_spacer,
    "linkrow": render_linkrow,
    "smallprint": render_smallprint,
}


def render_block(block: dict, theme: dict, *, zone: str = "body") -> str:
    return RENDERERS[block["type"]](block, theme, zone)
