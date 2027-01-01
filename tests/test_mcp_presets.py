"""list_presets over MCP: what each preset says, and finding some of them."""
import pytest

pytest.importorskip("mcp")

from htmail import marks, store
from tests.test_mcp_server import call, error_text, payload, tools

DOCUMENT = {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []}, "body": {"blocks": []},
            "footer": {"blocks": []}}


def found(**arguments):
    return [p["id"] for p in
            payload(call("list_presets", arguments))["presets"]]


@pytest.fixture
def starred():
    store.save_preset("Müştəri məktubu", DOCUMENT)
    marks.set_favorite("builtin", "wedding-arch", True)
    marks.change_own_tags("builtin", "wedding-arch", add=["Ailə"])


def test_with_no_arguments_everything_is_listed(starred):
    assert found() == [p["id"] for p in store.list_presets()]
    assert len(found()) == 20


def test_what_each_preset_says(starred):
    entry = next(p for p in payload(call("list_presets"))["presets"]
                 if p["slug"] == "wedding-arch")
    assert {k: entry[k] for k in ("favorite", "own_tags", "tags")} == {
        "favorite": True, "own_tags": ["Ailə"],
        "tags": ["invitation", "personal", "flowers", "illustrated",
                 "elegant", "light", "green"]}


def test_searching(starred):
    assert found(search="WEDDING") == ["builtin:wedding-arch"]
    assert found(search="musteri") == ["user:m-t-ri-m-ktubu"]
    assert found(search="wedding halloween") == []


def test_tags_of_one_kind_widen_and_of_two_narrow(starred):
    assert found(tags=["invitation", "orange"]) == [
        "builtin:halloween-pumpkins"]
    assert found(tags=["invitation", "orange", "green"]) == [
        "builtin:halloween-pumpkins", "builtin:wedding-arch"]
    assert found(tags=["ailə"]) == ["builtin:wedding-arch"]


def test_favorites_only(starred):
    assert found(favorites_only=True) == ["builtin:wedding-arch"]
    assert found(favorites_only=True, search="halloween") == []


def test_a_misspelt_tag_is_an_error_that_lists_the_tags():
    text = error_text(call("list_presets", {"tags": ["chrismas"]}))
    assert "no preset is tagged 'chrismas'; the tags are animals, " in text


def test_the_tool_describes_its_arguments_and_the_tags():
    tool = tools()["list_presets"]
    assert sorted(tool.input_schema["properties"]) == [
        "favorites_only", "search", "tags"]
    assert tool.input_schema.get("required", []) == []
    assert "Background: dark, light" in tool.description
