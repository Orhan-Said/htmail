"""WCAG AA contrast for the interface palette, in both themes.

The light palette shipped with three failures that nobody noticed until dark
mode was added, so this is measured rather than eyeballed from now on.

This checks the app chrome only. Colours inside a rendered email come from
the document's own theme, which the user controls.
"""
import re

import pytest

from htmail import config

CSS = config.PACKAGE_ROOT / "static" / "style.css"

AA_NORMAL = 4.5   # body text
AA_LARGE = 3.0    # 18pt+, and non-text UI affordances


def _luminance(colour: str) -> float:
    h = colour.lstrip("#")
    channels = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
              for c in channels]
    r, g, b = linear
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _tokens(block_pattern: str) -> dict:
    css = CSS.read_text(encoding="utf-8")
    match = re.search(block_pattern, css, re.DOTALL)
    assert match, f"no CSS block matched {block_pattern!r}"
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})", match.group(1)))


LIGHT = _tokens(r":root \{(.*?)\n\}")
DARK = _tokens(r':root\[data-theme="dark"\] \{(.*?)\n\}')

# (label, foreground token, background token, required ratio)
PAIRS = [
    ("body text on panel", "ink", "panel", AA_NORMAL),
    ("body text on chrome", "ink", "chrome", AA_NORMAL),
    ("body text on sunk", "ink", "sunk", AA_NORMAL),
    ("body text on paper", "ink", "paper", AA_NORMAL),
    ("muted text on panel", "muted", "panel", AA_NORMAL),
    ("muted text on chrome", "muted", "chrome", AA_NORMAL),
    ("faint labels on panel", "faint", "panel", AA_NORMAL),
    ("faint labels on chrome", "faint", "chrome", AA_NORMAL),
    ("links on panel", "blue", "panel", AA_NORMAL),
    ("links on chrome", "blue", "chrome", AA_NORMAL),
    ("send button label", "on-accent", "blue", AA_NORMAL),
    ("selected preset text", "blue", "blue-soft", AA_NORMAL),
    ("error text on panel", "red", "panel", AA_NORMAL),
    ("error text on its wash", "red", "red-soft", AA_NORMAL),
]

THEMES = [("light", LIGHT), ("dark", DARK)]


class TestContrast:
    @pytest.mark.parametrize("theme_name,theme", THEMES)
    @pytest.mark.parametrize("label,fg,bg,required", PAIRS)
    def test_pair_meets_aa(self, theme_name, theme, label, fg, bg, required):
        assert fg in theme, f"{theme_name} theme is missing --{fg}"
        assert bg in theme, f"{theme_name} theme is missing --{bg}"
        ratio = contrast(theme[fg], theme[bg])
        assert ratio >= required, (
            f"{theme_name}: {label} is {ratio:.2f}:1, needs {required}:1 "
            f"({theme[fg]} on {theme[bg]})"
        )

    @pytest.mark.parametrize("theme_name,theme", THEMES)
    def test_both_themes_define_every_token(self, theme_name, theme):
        required = {"paper", "chrome", "panel", "sunk", "ink", "muted",
                    "faint", "rule", "blue", "blue-hover", "blue-soft",
                    "red", "red-soft", "red-rule", "on-accent"}
        assert required <= set(theme), (
            f"{theme_name} is missing: {sorted(required - set(theme))}")

    @pytest.mark.parametrize("theme_name,theme", THEMES)
    def test_the_grey_hierarchy_is_ordered(self, theme_name, theme):
        """ink reads strongest, then muted, then faint. If two collapse into
        each other the emphasis levels stop meaning anything."""
        panel = theme["panel"]
        ink, muted, faint = (contrast(theme[t], panel)
                             for t in ("ink", "muted", "faint"))
        assert ink > muted > faint, (
            f"{theme_name}: ink {ink:.2f} / muted {muted:.2f} / "
            f"faint {faint:.2f} are not in descending order")


def test_light_theme_has_no_dark_only_tokens_missing():
    """Guards the failure mode where a token is added to one theme only and
    the other silently falls back to a light value on a dark ground."""
    assert set(LIGHT) == set(DARK), (
        f"only in light: {sorted(set(LIGHT) - set(DARK))}; "
        f"only in dark: {sorted(set(DARK) - set(LIGHT))}")
