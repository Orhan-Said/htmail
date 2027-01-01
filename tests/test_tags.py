"""The words presets are tagged with, and the shapes a tag may have.

htmail/tags.py is the only list of them: the page, the feed builder and the
MCP server all ask it.
"""
import time

import pytest

from htmail import tags


class TestTheVocabulary:
    def test_the_facets_and_their_tags_in_order(self):
        assert [(f["key"], f["label"], [t["tag"] for t in f["tags"]])
                for f in tags.vocabulary()] == [
            ("type", "Type", [
                "invitation", "greeting", "congratulations", "thank-you",
                "announcement", "offer", "newsletter", "guide", "reminder",
                "notice", "confirmation", "letter", "outreach", "follow-up",
                "receipt"]),
            ("for", "For", [
                "personal", "business", "team", "shop", "restaurant",
                "charity", "community", "school", "kids", "grown-ups"]),
            ("picture", "Picture", [
                "flowers", "food", "drinks", "animals", "nature", "gifts",
                "lights", "buildings", "objects"]),
            ("style", "Style", [
                "illustrated", "plain", "elegant", "playful"]),
            ("background", "Background", ["dark", "light"]),
            ("color", "Color", [
                "red", "orange", "yellow", "green", "blue", "purple", "pink",
                "brown", "gray", "white"]),
        ]

    def test_no_tag_is_in_two_facets(self):
        every = [t["tag"] for f in tags.vocabulary() for t in f["tags"]]
        assert len(every) == 50
        assert len(set(every)) == 50
        assert tags.KNOWN == frozenset(every)

    def test_a_caller_cannot_change_it(self):
        tags.vocabulary()[0]["tags"].clear()
        assert len(tags.vocabulary()[0]["tags"]) == 15

    @pytest.mark.parametrize("tag, shown", [
        ("thank-you", "Thank you"), ("follow-up", "Follow-up"),
        ("grown-ups", "Grown-ups"), ("kids", "Kids"),
        ("easter-egg-hunt", "Easter egg hunt")])
    def test_a_tag_as_people_read_it(self, tag, shown):
        assert tags.label(tag) == shown


class TestTagsFromAFeed:
    """Untrusted and cosmetic: whatever is not a tag is dropped, and
    nothing raises."""

    def test_well_formed_tags_are_kept_in_order(self):
        assert tags.clean(["kids", "greeting", "not-known-here"]) == [
            "kids", "greeting", "not-known-here"]

    @pytest.mark.parametrize("raw", [
        None, "kids", 7, True, {"kids": 1}, [], ["Kids"], ["two words"],
        ["-kids"], ["a--b"], [""], ["kids\n"], [None], [["kids"]],
        ["<b>x</b>"], ["x" * 33]])
    def test_anything_else_is_dropped(self, raw):
        assert tags.clean(raw) == []

    def test_a_bad_tag_does_not_take_the_good_ones_with_it(self):
        assert tags.clean(["kids", 5, "Bad Tag", "dark", "kids"]) == [
            "kids", "dark"]

    def test_a_preset_can_show_sixteen(self):
        many = [f"t{n}" for n in range(500)]
        assert tags.clean(many) == [f"t{n}" for n in range(16)]


class TestThePersonsOwnTags:
    @pytest.mark.parametrize("typed, kept", [
        ("clients", "clients"), ("  Q1   plans ", "Q1 plans"),
        ("a\tb\nc", "a b c"), ("Ailə üçün", "Ailə üçün"),
        ("می\u200cخواهم", "می\u200cخواهم"), ("新年", "新年"),
        ("Cafe\u0301", "Café"), ("a\u202eb\x07", "ab"),
        ("<b>", "<b>"), ("x" * 40, "x" * 40)])
    def test_what_is_kept(self, typed, kept):
        assert tags.own_tag(typed) == kept

    @pytest.mark.parametrize("typed, why", [
        ("", "a tag cannot be empty"),
        (" \n ", "a tag cannot be empty"),
        ("\u202e", "a tag cannot be empty"),
        ("\u200b\u200d", "a tag cannot be empty"),
        ("x" * 41, "a tag can have at most 40 characters"),
        (7, "a tag must be text"),
        (None, "a tag must be text")])
    def test_what_is_refused(self, typed, why):
        with pytest.raises(tags.TagError) as refused:
            tags.own_tag(typed)
        assert str(refused.value) == why

    def test_a_huge_one_is_refused_at_once(self):
        began = time.perf_counter()
        with pytest.raises(tags.TagError, match="at most 40"):
            tags.own_tag("a" + "\u0344" * 60_000 + "\u0323" * 60_000)
        assert time.perf_counter() - began < 1

    @pytest.mark.parametrize("typed", [
        "\u200b", "\u200b \u200b", "\u200d\u3000\u200c", "\x07 \x07",
        "\u202e \u2066", "\u3164", "\u115f\u1160", "\uffa0 \u200b",
        "\u2800\u2800", "\u034f", "\ufe0f", "\u0301"])
    def test_one_that_nobody_can_see_is_refused(self, typed):
        with pytest.raises(tags.TagError, match="a tag cannot be empty"):
            tags.own_tag(typed)

    @pytest.mark.parametrize("typed, kept", [
        ("a \u202e b", "a b"), ("a \x07 b", "a b"), ("a\tb\nc", "a b c"),
        ("\u202e a", "a")])
    def test_what_is_left_out_leaves_no_double_space(self, typed, kept):
        assert tags.own_tag(typed) == kept

    def test_half_a_character_is_dropped(self):
        """A lone surrogate is legal in JSON and cannot be saved as UTF-8."""
        assert tags.own_tag("a\ud800b") == "ab"

    @pytest.mark.parametrize("one, other", [
        ("Clients", "cLIENTS"), ("İlkin", "ilkin"), ("IŞIQ", "ışıq"),
        ("ŞƏKƏR", "şəkər"), ("Éclair", "éclair")])
    def test_the_same_tag_in_other_capitals(self, one, other):
        assert tags.own_key(one) == tags.own_key(other)

    @pytest.mark.parametrize("one, other", [
        ("resume", "résumé"), ("seker", "şəkər"), ("q1", "q2")])
    def test_different_tags(self, one, other):
        assert tags.own_key(one) != tags.own_key(other)


class TestOneTagWrittenInTwoWays:
    """An accent can be one character with its letter or one of its own."""
    whole, apart = "Caf\u00e9", "Cafe\u0301"

    def test_they_are_one_tag(self):
        assert tags.own_key(self.whole) == tags.own_key(self.apart)

    def test_either_takes_the_other_off(self):
        assert tags.changed_own([self.whole], remove=[self.apart]) == []
        assert tags.changed_own([self.apart], remove=[self.whole]) == []

    def test_a_huge_one_is_compared_at_once(self):
        began = time.perf_counter()
        tags.own_key("a" + "\u0344" * 60_000 + "\u0323" * 60_000)
        assert time.perf_counter() - began < 1


class TestChangingThem:
    def test_adding_keeps_the_order_and_the_first_spelling(self):
        assert tags.changed_own(["Clients"], add=["Q1", " clients "]) == [
            "Clients", "Q1"]

    def test_removing_ignores_capitals_and_what_is_not_there(self):
        assert tags.changed_own(["Clients", "Q1"],
                                remove=["CLIENTS", "nope"]) == ["Q1"]

    def test_removing_then_adding_respells(self):
        assert tags.changed_own(["clients"], add=["Clients"],
                                remove=["clients"]) == ["Clients"]

    def test_twenty_at_most(self):
        twenty = [f"t{n}" for n in range(20)]
        assert tags.changed_own(twenty[:19], add=["t19"]) == twenty
        with pytest.raises(tags.TagError,
                           match="a preset can have at most 20 tags of your"):
            tags.changed_own(twenty, add=["one more"])

    def test_twenty_already_there_can_be_added_again(self):
        twenty = [f"t{n}" for n in range(20)]
        assert tags.changed_own(twenty, add=["T5"]) == twenty

    @pytest.mark.parametrize("bad", ["Q1", {"a": 1}, 4])
    def test_a_list_is_needed(self, bad):
        with pytest.raises(tags.TagError, match="tags must be a list"):
            tags.changed_own([], add=bad)
