import pytest

from htmail.render.document import (
    SCHEMA_VERSION,
    DocumentError,
    empty_document,
    iter_blocks,
    render_document,
    validate_document,
)


def doc(**over):
    base = {
        "version": SCHEMA_VERSION,
        "subject": "Hello",
        "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": [
            {"id": "b1", "type": "paragraph", "text": "Hi there"}]},
        "footer": {"blocks": []},
    }
    return {**base, **over}


class TestValidation:
    def test_valid_document_round_trips(self):
        out = validate_document(doc())
        assert out["body"]["blocks"][0]["text"] == "Hi there"

    def test_empty_document_is_valid(self):
        assert validate_document(empty_document())

    def test_unknown_version_rejected(self):
        with pytest.raises(DocumentError) as e:
            validate_document(doc(version=99))
        assert e.value.path == "version"

    def test_missing_version_rejected(self):
        raw = doc()
        del raw["version"]
        with pytest.raises(DocumentError) as e:
            validate_document(raw)
        assert e.value.path == "version"

    def test_unknown_zone_rejected(self):
        with pytest.raises(DocumentError) as e:
            validate_document({**doc(), "sidebar": {"blocks": []}})
        assert e.value.path == "sidebar"

    def test_missing_zone_defaults_to_empty(self):
        raw = doc()
        del raw["header"]
        assert validate_document(raw)["header"]["blocks"] == []

    def test_block_error_path_includes_zone_and_index(self):
        bad = doc(body={"blocks": [
            {"id": "b1", "type": "paragraph", "text": "ok"},
            {"id": "b2", "type": "nope"},
        ]})
        with pytest.raises(DocumentError) as e:
            validate_document(bad)
        assert e.value.path == "body.blocks[1].type"

    def test_theme_error_is_reported_as_a_document_error(self):
        with pytest.raises(DocumentError) as e:
            validate_document(doc(theme={"accent": "red"}))
        assert e.value.path == "theme.accent"

    def test_duplicate_block_ids_rejected(self):
        bad = doc(body={"blocks": [
            {"id": "same", "type": "paragraph", "text": "a"},
            {"id": "same", "type": "paragraph", "text": "b"},
        ]})
        with pytest.raises(DocumentError) as e:
            validate_document(bad)
        assert "same" in str(e.value)

    def test_subject_must_be_a_string(self):
        with pytest.raises(DocumentError) as e:
            validate_document(doc(subject=3))
        assert e.value.path == "subject"

    def test_input_is_not_mutated(self):
        raw = doc()
        validate_document(raw)
        assert "align" not in raw["body"]["blocks"][0]


class TestIterBlocks:
    def test_yields_zone_and_block_in_document_order(self):
        d = validate_document(doc(
            header={"blocks": [{"id": "h", "type": "heading", "text": "T"}]},
            footer={"blocks": [{"id": "f", "type": "smallprint", "text": "x"}]},
        ))
        assert [z for z, _ in iter_blocks(d)] == ["header", "body", "footer"]


class TestRender:
    def test_produces_a_full_html_document(self):
        out = render_document(validate_document(doc()))
        assert out.startswith("<!DOCTYPE html>")
        assert "<html" in out and "</html>" in out
        assert 'charset="utf-8"' in out

    def test_subject_becomes_the_title_and_is_escaped(self):
        out = render_document(validate_document(doc(subject="<b>&hi</b>")))
        assert "<title>&lt;b&gt;&amp;hi&lt;/b&gt;</title>" in out

    def test_canvas_and_width_come_from_the_theme(self):
        d = validate_document(doc(theme={"canvas": "#000000", "width": 480}))
        out = render_document(d)
        assert "#000000" in out
        assert "480" in out

    def test_media_query_block_is_present_for_small_screens(self):
        out = render_document(validate_document(doc()))
        assert "@media" in out
        assert "max-width" in out

    def test_block_content_appears(self):
        out = render_document(validate_document(doc()))
        assert "Hi there" in out

    def test_preheader_is_hidden_and_derived_from_first_text(self):
        out = render_document(validate_document(doc()))
        assert "Hi there" in out
        assert "display:none" in out
