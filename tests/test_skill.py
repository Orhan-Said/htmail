"""The Claude skill in skills/htmail/, held to the code it describes.

A model that loads the skill calls the tools it names, with the arguments
it lists, and runs the commands it shows. So its tool table must match the
tools the MCP server registers, both ways round; every tool or argument name
it cites must be one the server has; and its commands must be ones the
README documents and pyproject installs. A tool renamed or added, or an
argument added, fails here until the skill says so too.
"""
import json
import re
import tomllib

import pytest
import yaml

from tests.paths import REPO_ROOT

SKILL = REPO_ROOT / "skills" / "htmail" / "SKILL.md"
README = REPO_ROOT / "README.md"
PYPROJECT = tomllib.loads(
    (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
# Absolute: PyPI shows the README with no repository around it.
SKILL_URL = "https://github.com/Orhan-Said/htmail/tree/main/skills/htmail"

CODE_SPAN = re.compile(r"`([^`\n]+)`")
BASH_BLOCK = re.compile(r"^```bash\n(.*?)^```", re.DOTALL | re.MULTILINE)
# A bare snake_case name in backticks, such as `send_email` or
# `in_reply_to`: how the skill writes a tool, an argument or a result key.
SNAKE_NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+")


def skill() -> str:
    return SKILL.read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    """The lines under `heading`, up to the next heading of its level."""
    level = heading.split(" ", 1)[0] + " "
    lines = text.splitlines()
    start = lines.index(heading) + 1
    end = next((i for i in range(start, len(lines))
                if lines[i].startswith(level)), len(lines))
    return "\n".join(lines[start:end])


def tool_table(text: str) -> dict[str, tuple[set[str], set[str]]]:
    """Each row of the table under "## Tools", as {tool: (required,
    optional)}: a row reads | `tool` | `arg`, ... | `arg`, ... | ... |."""
    rows = {}
    for line in section(text, "## Tools").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not re.fullmatch(r"`[a-z_]+`", cells[0]):
            continue
        name = cells[0].strip("`")
        assert name not in rows, f"{name} has two rows in the tool table"
        rows[name] = (set(CODE_SPAN.findall(cells[1])),
                      set(CODE_SPAN.findall(cells[2])))
    return rows


def commands(text: str) -> list[str]:
    """Every command line in the text's bash blocks."""
    return [line.strip() for block in BASH_BLOCK.findall(text)
            for line in block.splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def frontmatter(text: str) -> dict:
    assert text.startswith("---\n"), "SKILL.md opens with YAML frontmatter"
    head, end, _ = text.removeprefix("---\n").partition("\n---\n")
    assert end, "the frontmatter is closed by a --- line"
    return yaml.safe_load(head)


@pytest.fixture
def server():
    pytest.importorskip("mcp")
    from htmail.mcp_server import server as server_module
    return server_module


def run_client(server, calls):
    """Run calls(client) against the real server over the SDK's
    in-process client, and return what it returns."""
    import anyio
    from mcp import Client

    async def run():
        async with Client(server.create_server()) as client:
            return await calls(client)
    return anyio.run(run)


@pytest.fixture
def registered(server) -> dict[str, dict]:
    """Each tool the server registers, with its input schema."""
    async def listed(client):
        return (await client.list_tools()).tools
    return {tool.name: tool.input_schema
            for tool in run_client(server, listed)}


def server_names(server, registered) -> set[str]:
    """Every name a model meets using the server: its tools, their
    arguments, the fields list_elements describes, and the keys
    list_elements and preview_email return."""
    async def answers(client):
        def body(result):
            assert not result.is_error, result.content[0].text
            return json.loads(result.content[0].text)
        listed = body(await client.call_tool("list_elements", {}))
        preview = body(await client.call_tool("preview_email", {
            "document": listed["example"], "include_html": True}))
        return listed, preview

    listed, preview = run_client(server, answers)
    arguments = {name for schema in registered.values()
                 for name in schema.get("properties", {})}
    fields = {name for element in listed["elements"].values()
              for name in element["fields"]}
    return {*registered, *arguments, *fields, *listed, *preview}


def test_the_skill_says_when_to_load_it():
    meta = frontmatter(skill())
    assert sorted(meta) == ["description", "name"]
    assert meta["name"] == SKILL.parent.name == "htmail"
    assert meta["description"].startswith("Use when")
    assert len(meta["description"]) <= 1024


def test_the_tool_table_lists_every_registered_tool(registered):
    assert sorted(tool_table(skill())) == sorted(registered)


def test_the_tool_table_gives_each_tools_arguments(registered):
    expected = {}
    for name, schema in registered.items():
        required = set(schema.get("required", []))
        expected[name] = (required,
                          set(schema.get("properties", {})) - required)
    assert tool_table(skill()) == expected


def test_every_tool_or_argument_the_skill_names_is_the_servers(
        server, registered):
    cited = {span for span in CODE_SPAN.findall(skill())
             if SNAKE_NAME.fullmatch(span)}
    assert set(registered) <= cited
    assert cited - server_names(server, registered) == set()


def test_every_command_in_the_skill_is_one_the_readme_gives():
    readme = README.read_text(encoding="utf-8")
    documented = {*commands(readme), *CODE_SPAN.findall(readme)}
    shown = commands(skill())
    assert shown
    assert [line for line in shown if line not in documented] == []


def test_every_extra_and_program_the_skill_names_is_installed():
    text = skill()
    extras = {extra for named in re.findall(r"htmail\[([a-z,]+)\]", text)
              for extra in named.split(",")}
    assert "mcp" in extras
    assert extras <= set(PYPROJECT["project"]["optional-dependencies"])
    programs = {span for span in CODE_SPAN.findall(text)
                if re.fullmatch(r"htmail(-[a-z]+)?", span)}
    assert {"htmail", "htmail-mcp"} <= programs
    assert programs <= set(PYPROJECT["project"]["scripts"])


def test_the_readme_points_at_the_skill():
    assert SKILL_URL.endswith("/" + SKILL.parent.relative_to(
        REPO_ROOT).as_posix())
    assert SKILL_URL in README.read_text(encoding="utf-8")
