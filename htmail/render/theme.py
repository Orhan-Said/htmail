"""Theme validation and the font stacks blocks render against."""
import re

from htmail.shown import shown

HEX = re.compile(r"\A#[0-9a-fA-F]{6}\Z")

FONT_STACKS = {
    "system": (
        "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
        "Helvetica,Arial,sans-serif"
    ),
    "serif": "Georgia,'Times New Roman',Times,serif",
    "mono": "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace",
}

DEFAULT_THEME = {
    "accent": "#1a56db",
    "text": "#1f2937",
    "muted": "#6b7280",
    "bg": "#ffffff",
    "canvas": "#f3f4f6",
    "font": "system",
    "width": 600,
}

_COLOUR_KEYS = ("accent", "text", "muted", "bg", "canvas")
MIN_WIDTH, MAX_WIDTH = 480, 800


class ThemeError(ValueError):
    def __init__(self, message: str, field: str):
        super().__init__(message)
        self.field = field


def validate_theme(raw: dict | None) -> dict:
    raw = raw or {}
    unknown = set(raw) - set(DEFAULT_THEME)
    if unknown:
        key = min(unknown)
        raise ThemeError(f"unknown theme key {shown(key)}", f"theme.{key}")

    theme = {**DEFAULT_THEME, **raw}

    for key in _COLOUR_KEYS:
        value = theme[key]
        if not isinstance(value, str) or not HEX.match(value):
            raise ThemeError(
                f"{key} must be a #rrggbb colour, got {shown(value)}",
                f"theme.{key}"
            )

    if theme["font"] not in FONT_STACKS:
        allowed = ", ".join(sorted(FONT_STACKS))
        raise ThemeError(
            f"font must be one of {allowed}, got {shown(theme['font'])}",
            "theme.font"
        )

    width = theme["width"]
    if not isinstance(width, int) or isinstance(width, bool):
        raise ThemeError(f"width must be an integer, got {shown(width)}",
                         "theme.width")
    if not MIN_WIDTH <= width <= MAX_WIDTH:
        raise ThemeError(
            f"width must be between {MIN_WIDTH} and {MAX_WIDTH}, got {width}",
            "theme.width",
        )

    return theme


def font_stack(theme: dict) -> str:
    return FONT_STACKS[theme["font"]]
