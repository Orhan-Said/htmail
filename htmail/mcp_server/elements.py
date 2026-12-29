"""What a document may contain, worded for a model.

Generated from the validator's own SPECS, so it cannot promise a field the
validator refuses, and a new field shows up here without anyone remembering
to document it. Only the plain-English wording of each kind is written by
hand, and a kind with no wording fails loudly instead of going undescribed.
"""
from htmail.render.blocks import (
    BLOCK_TYPES,
    MAX_SPACER,
    MIN_SPACER,
    NETWORKS,
    REQUIRED,
    SPECS,
)
from htmail.render.document import SCHEMA_VERSION, ZONES
from htmail.render.theme import DEFAULT_THEME, FONT_STACKS, MAX_WIDTH, MIN_WIDTH

_URL = "an https: or mailto: URL"

KINDS = {
    "str": "text",
    "address": "a plain email address, or empty",
    "bool": "true or false",
    "level": "1 or 2",
    "align": "left or center",
    "divider_style": "solid or dashed",
    "spacing": "sm, md or lg",
    "width": "an integer number of pixels; 0 means full width",
    "spacer_height": f"an integer from {MIN_SPACER} to {MAX_SPACER} (pixels)",
    "link": _URL,
    "link_optional": f"{_URL}, or empty",
    # cid: is valid too, but only the app can attach the image it names.
    "image": "an https: image URL",
    "str_list": "a list of text items",
    "social_links": ("a list of {network, href}; network is one of "
                     + ", ".join(NETWORKS)),
    "labelled_links": "a list of {label, href}",
}

INLINE_MARKUP = ("Text fields accept **bold**, *italic* and [label](url) "
                 "links. Links must be https: or mailto:.")


def _field(kind: str, default) -> dict:
    if default is REQUIRED:
        return {"required": True, "accepts": KINDS[kind]}
    return {"required": False, "default": default, "accepts": KINDS[kind]}


def _theme() -> dict:
    accepts = {
        "font": " or ".join(", ".join(sorted(FONT_STACKS)).rsplit(", ", 1)),
        "width": f"an integer from {MIN_WIDTH} to {MAX_WIDTH} (pixels)",
    }
    return {key: {"default": default,
                  "accepts": accepts.get(key, "a #rrggbb colour")}
            for key, default in DEFAULT_THEME.items()}


def _example() -> dict:
    return {
        "version": SCHEMA_VERSION,
        "subject": "Notes from Thursday",
        "theme": {"accent": "#0f766e"},
        "header": {"blocks": [
            {"id": "h1", "type": "heading", "text": "Notes from Thursday"},
        ]},
        "body": {"blocks": [
            {"id": "b1", "type": "paragraph",
             "text": "Thanks for the time. The **two decisions** we made:"},
            {"id": "b2", "type": "list",
             "items": ["Ship the beta on the 3rd", "Keep the old API a month"]},
            {"id": "b3", "type": "button", "label": "Read the full notes",
             "href": "https://example.com/notes"},
            {"id": "b4", "type": "signature", "name": "Your Name"},
        ]},
        "footer": {"blocks": [
            {"id": "f1", "type": "smallprint",
             "text": "Sent with htmail."},
        ]},
    }


def catalogue() -> dict:
    return {
        "document": {
            "version": SCHEMA_VERSION,
            "zones": list(ZONES),
            "shape": ("{version, subject, theme, header: {blocks: [...]}, "
                      "body: {blocks: [...]}, footer: {blocks: [...]}}"),
            "blocks": ("Each block is {id, type, ...fields}. The id is any "
                       "non-empty string unique within the document."),
        },
        "theme": _theme(),
        "elements": {
            name: {"fields": {field: _field(kind, default)
                              for field, kind, default in SPECS[name]}}
            for name in BLOCK_TYPES
        },
        "inline_markup": INLINE_MARKUP,
        "example": _example(),
    }
