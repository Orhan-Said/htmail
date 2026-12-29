import pytest

from htmail.render.theme import DEFAULT_THEME, ThemeError, font_stack, validate_theme


def test_none_yields_defaults():
    assert validate_theme(None) == DEFAULT_THEME


def test_partial_theme_is_filled_from_defaults():
    theme = validate_theme({"accent": "#ff0000"})
    assert theme["accent"] == "#ff0000"
    assert theme["text"] == DEFAULT_THEME["text"]


def test_input_is_not_mutated():
    raw = {"accent": "#ff0000"}
    validate_theme(raw)
    assert raw == {"accent": "#ff0000"}


@pytest.mark.parametrize("bad", ["red", "#fff", "#12345g", "", "#1234567"])
def test_bad_colour_rejected(bad):
    with pytest.raises(ThemeError) as e:
        validate_theme({"accent": bad})
    assert e.value.field == "theme.accent"


@pytest.mark.parametrize("width", [479, 801, "600", None])
def test_width_out_of_range_rejected(width):
    with pytest.raises(ThemeError) as e:
        validate_theme({"width": width})
    assert e.value.field == "theme.width"


@pytest.mark.parametrize("width", [480, 600, 800])
def test_width_bounds_are_inclusive(width):
    assert validate_theme({"width": width})["width"] == width


def test_unknown_font_rejected():
    with pytest.raises(ThemeError) as e:
        validate_theme({"font": "comic"})
    assert e.value.field == "theme.font"


def test_unknown_key_rejected():
    with pytest.raises(ThemeError) as e:
        validate_theme({"nope": 1})
    assert e.value.field == "theme.nope"


def test_font_stack_resolves():
    assert "Georgia" in font_stack(validate_theme({"font": "serif"}))
