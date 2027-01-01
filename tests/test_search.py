"""Finding presets by words and tags, as the MCP server does.

The page has the same rules in filter.js. LETTERS below is checked against
both, here and in test_e2e_filter.py, so the two cannot drift apart.
"""
import time

import pytest

from htmail import search

# (as written, as it is compared)
LETTERS = [
    ("Şekərbura", "sekerbura"), ("ŞƏKƏRBURA", "sekerbura"),
    ("IŞIQ", "isiq"), ("ışıq", "isiq"), ("İlk", "ilk"),
    ("Crème Brûlée", "creme brulee"), ("Straße", "strasse"),
    ("Łódź", "lodz"), ("Smørrebrød", "smorrebrod"), ("Đà Nẵng", "da nang"),
    ("Œuvre", "oeuvre"), ("Ærø", "aero"), ("ＡＢＣ", "abc"),
    ("ΟΔΟΣ οδός", "οδοσ οδοσ"), ("Новый Йод", "новыи иод"),
    ("新年", "新年"), ("", ""),
]


@pytest.mark.parametrize("written, compared", LETTERS)
def test_capitals_and_accents_make_no_difference(written, compared):
    assert search.fold(written) == compared


def test_thousands_of_accents_take_no_time():
    """Putting accents in order takes time that grows with the square of
    their number, and the text comes from a feed."""
    began = time.perf_counter()
    assert search.fold("a" + "\u0344" * 40_000 + "\u0323" * 40_000) == "a"
    assert time.perf_counter() - began < 1


def preset(slug, name, *, tags=(), own_tags=(), favorite=False,
           description=""):
    return {"id": f"builtin:{slug}", "slug": slug, "name": name,
            "description": description, "revision": 1, "source": "builtin",
            "tags": list(tags), "own_tags": list(own_tags),
            "favorite": favorite}


PRESETS = [
    preset("robin", "Christmas: Robin", description="A bird on a branch.",
           tags=["greeting", "personal", "animals", "red"]),
    preset("sale", "Christmas: Sale", tags=["offer", "shop", "green"],
           own_tags=["Müştərilər"], favorite=True),
    preset("plov", "Nowruz: Şah plov", description="Dinner for the family.",
           tags=["invitation", "personal", "food", "green", "from-later"]),
    preset("thanks", "Teacher", tags=["thank-you", "school", "red"]),
]


def found(**wanted):
    return [p["slug"] for p in search.select(PRESETS, **wanted)]


class TestWords:
    @pytest.mark.parametrize("words, slugs", [
        ("", ["robin", "sale", "plov", "thanks"]),
        ("   ", ["robin", "sale", "plov", "thanks"]),
        ("christmas", ["robin", "sale"]),
        ("sah PLOV", ["plov"]),
        ("plov nowruz", ["plov"]),
        ("bird", ["robin"]),
        ("thank you", ["thanks"]),
        ("thank-you", ["thanks"]),
        ("musteriler", ["sale"]),
        ("christmas food", []),
        ("from later", ["plov"]),
    ])
    def test_every_word_must_be_somewhere(self, words, slugs):
        assert found(search=words) == slugs

    def test_a_word_does_not_run_on_from_one_part_to_the_next(self):
        assert found(search="robina") == []


class TestTags:
    @pytest.mark.parametrize("wanted, slugs", [
        (["red"], ["robin", "thanks"]),
        (["red", "green"], ["robin", "sale", "plov", "thanks"]),
        (["green", "personal"], ["plov"]),
        (["Thank you"], ["thanks"]),
        (["THANK-YOU"], ["thanks"]),
        (["müştərilər"], ["sale"]),
        (["müştərilər", "red"], []),
        (["from-later"], ["plov"]),
        (["receipt"], []),
        ([], ["robin", "sale", "plov", "thanks"]),
    ])
    def test_any_of_one_kind_and_each_kind(self, wanted, slugs):
        assert found(tags=wanted) == slugs

    def test_a_hyphen_is_a_space_only_in_a_tag_that_comes_with_a_preset(self):
        """"Q-1" and "Q 1" are two tags of the person's own, and the page
        shows them as two."""
        entries = [preset("hyphen", "A", own_tags=["Q-1"]),
                   preset("space", "B", own_tags=["Q 1"]),
                   preset("card", "C", tags=["thank-you"]),
                   preset("own", "D", own_tags=["Thank-you"])]

        def slugs(tag):
            return [p["slug"] for p in search.select(entries, tags=[tag])]
        assert slugs("q-1") == ["hyphen"]
        assert slugs("Q 1") == ["space"]
        assert slugs("thank you") == ["card"]
        assert slugs("thank-you") == ["card", "own"]

    def test_an_accent_written_apart_finds_the_same_tag(self):
        entries = [preset("cafe", "A", own_tags=["Caf\u00e9"])]
        assert search.select(entries, tags=["cafe\u0301"]) == entries

    def test_a_tag_that_is_nowhere_is_an_error(self):
        with pytest.raises(ValueError, match="no preset is tagged 'chrismas'"):
            found(tags=["red", "chrismas"])


def test_favorites_only():
    assert found(favorites_only=True) == ["sale"]
    assert found(favorites_only=True, search="robin") == []


def test_everything_together():
    assert found(search="christmas", tags=["green"],
                 favorites_only=True) == ["sale"]
