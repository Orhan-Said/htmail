"""What docs/releasing.md tells the owner to set up and run by hand.

The setup steps name values that must match release.yml and the setup
check exactly: PyPI checks the workflow file and environment name, and an
environment's rules decide which runs can use it.
"""
import json
import re
import subprocess
import tomllib

import pytest
import yaml

from tests.github_answers import tool
from tests.markdown_code import blocks, spans
from tests.markdown_prose import code as element_code
from tests.markdown_prose import elements, left_out, render, walk
from tests.markdown_prose import prose as element_prose
from tests.paths import REPO_ROOT

GUIDE = (REPO_ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")
# Each block GitHub shows in the guide, whatever its fence.
BLOCKS = [block.code for block in blocks(GUIDE)]
SETUP = GUIDE.split("## One-time setup", 1)[1].split("\n## ", 1)[0]
EACH_RELEASE = GUIDE.split("## Each release", 1)[1].split("\n## ", 1)[0]
FAILURES = GUIDE.split("## When a release fails", 1)[1].split("\n## ", 1)[0]
REHEARSE = GUIDE.split("## Rehearse on TestPyPI", 1)[1].split("\n## ", 1)[0]
TESTS = yaml.safe_load((REPO_ROOT / ".github" / "workflows" /
                        "tests.yml").read_text(encoding="utf-8"))["jobs"]
RELEASE = yaml.safe_load((REPO_ROOT / ".github" / "workflows" /
                          "release.yml").read_text(encoding="utf-8"))
JOBS = RELEASE["jobs"]

sc = tool("setup_check")


def step(number):
    """The text of one numbered setup step."""
    found = re.search(rf"^{number}\. (.*?)(?=^\d+\. |\Z)", SETUP,
                      re.MULTILINE | re.DOTALL)
    assert found, number
    return found.group(1)


def prose(text):
    """text with each run of whitespace, line breaks included, as a space."""
    return " ".join(text.split())


def test_the_guide_has_the_owner_apply_every_ruleset():
    names = sorted(path.name for path in
                   (REPO_ROOT / ".github" / "rulesets").glob("*.json"))
    assert names == ["protect-main.json", "release-tags-create.json",
                     "release-tags-freeze.json"]
    for name in names:
        ruleset = json.loads((REPO_ROOT / ".github" / "rulesets" /
                              name).read_text(encoding="utf-8"))
        assert f".github/rulesets/{name}" in SETUP, name
        assert f"*{ruleset['name']}*" in prose(SETUP), name


def test_the_guide_says_why_each_gh_command_names_github_com():
    assert ("Each `gh` command in this guide names github.com, and the "
            "repository when it takes one. Without them gh sends a call to "
            "the host in `GH_HOST`, or to the only one it has a login for, "
            "and takes the repository from `GH_REPO` or the checkout's "
            "remotes.") in prose(step(2))


def test_the_main_ruleset_is_updated_in_place_from_its_file():
    """It already exists, and importing the file again would make a second
    ruleset of the same name, which the setup check refuses."""
    assert any("--method PUT" in command and
               "--input .github/rulesets/protect-main.json" in command
               for command in BLOCKS)


def test_the_publisher_fields_match_the_workflow_and_the_project():
    rows = dict(re.findall(r"^ *\| (.+?) \| `(.+?)` \|$", step(6),
                           re.MULTILINE))
    with open(REPO_ROOT / "pyproject.toml", "rb") as handle:
        project = tomllib.load(handle)["project"]["name"]
    assert rows == {
        "PyPI project name": project,
        "Owner": "Orhan-Said",
        "Repository name": "htmail",
        "Workflow name": "release.yml",
        "Environment name": JOBS["pypi"]["environment"]["name"],
    }
    assert (REPO_ROOT / ".github" / "workflows" / rows["Workflow name"]
            ).is_file()
    testpypi = JOBS["testpypi"]["environment"]["name"]
    assert f"environment name `{testpypi}`" in prose(step(7))


def test_the_environment_rules_are_the_ones_the_setup_check_wants():
    found = {name: ((rule, kind),) for name, kind, rule in re.findall(
        r"- `(\w+)`: .*? the (tag|branch) rule `([^`]+)`", prose(step(5)))}
    assert found == sc.ENVIRONMENTS
    assert set(found) == {job["environment"]["name"]
                          for job in JOBS.values() if "environment" in job}


def test_the_guide_turns_on_private_vulnerability_reporting():
    """SECURITY.md sends reporters to it, and GitHub offers it only once the
    repository is public."""
    assert "Report a vulnerability" in (REPO_ROOT / "SECURITY.md").read_text(
        encoding="utf-8")
    assert "private vulnerability reporting" in prose(step(3)).lower()
    assert any(command.strip() == "gh api --hostname github.com --method PUT "
               "repos/Orhan-Said/htmail/private-vulnerability-reporting"
               for command in BLOCKS)


def test_the_setup_check_runs_after_setup_and_before_every_tag():
    command = "python3.12 tools/setup_check.py --repo Orhan-Said/htmail"
    assert any(command in text for text in BLOCKS)
    assert command in step(8)
    assert "setup check" in prose(EACH_RELEASE)
    assert "step 8" in prose(EACH_RELEASE)


def test_the_setup_check_step_names_what_it_asks():
    text = prose(step(8))
    assert "default branch is `main`" in text
    assert f"at least {sc.MIN_RETENTION_DAYS} days" in text
    assert f"requires `{sc.WINDOWS_CHECK[0]}`" in text
    assert "GitHub Actions is on" in text
    # The check matches no patterns, so the guide says which settings it
    # takes.
    assert ("GitHub Actions is on and allows all actions, or selected ones "
            "with the GitHub-owned ones allowed and none blocked by a pattern "
            "that starts with `!`") in text
    assert ("The check matches no patterns, so it also reports selected "
            "actions that leave the GitHub-owned ones out, even with a "
            "pattern for each action the workflows use.") in text
    assert all(f"`{file}`" in text for file in sc.WORKFLOWS)


def test_the_tag_rulesets_go_in_before_the_repository_goes_public():
    """No one else with write access gets a window to make a v* tag. Only
    a paid plan enforces rulesets on a private repository, so the guide
    says which plan the order needs and what to do on Free."""
    assert ".github/rulesets/release-tags-freeze.json" in step(2)
    assert ".github/rulesets/release-tags-create.json" in step(2)
    assert step(3).startswith("**Make the repository public.**")
    intro = prose(SETUP.split("\n1. ", 1)[0])
    assert "GitHub Pro or higher" in intro
    assert "On GitHub Free" in intro
    # Step 1 removes the self-hosted runners, which must go before the
    # repository is public.
    assert ("after step 1, make the repository public (step 3) before "
            "step 2") in intro


def test_the_imported_rulesets_are_checked_against_their_files_at_once():
    """GitHub may store a rule's parameters other than the file wrote them,
    and the setup check shows that as a difference."""
    text = prose(step(2))
    assert "setup check from step 8" in text
    assert "different from its file" in text


def test_the_windows_check_is_required_once_the_repository_is_public():
    """Billing blocks it while the repository is private, so protect main
    leaves it out until then, and a release would not wait for it."""
    name = TESTS["windows"]["name"]
    text = prose(step(4))
    assert f"`{name}`" in text
    assert "`.github/rulesets/protect-main.json`" in text
    assert "`tests/test_rulesets.py`" in text
    assert "PUT" in text
    # A job its if: skips reports success to a required check.
    assert "`if:`" in text
    assert "`tests/test_tests_workflow.py`" in text


TAG_STEP = (
    "sha=SHA\n"
    "main=$(gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/"
    "heads/main --jq .object.sha) &&\n"
    '  test -n "$sha" && test "$main" = "$sha" &&\n'
    "  tag=$(gh api --hostname github.com --method POST "
    "repos/Orhan-Said/htmail/git/tags -f tag=vX.Y.Z -f message=\"htmail "
    'X.Y.Z" -f object="$sha" -f type=commit --jq .sha) &&\n'
    "  gh api --hostname github.com --method POST "
    'repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/vX.Y.Z -f sha="$tag"'
    "\n")
NOTED = "1" * 40


def test_the_tag_is_made_through_github_s_api_at_the_noted_commit():
    """git fetch and push follow url.*.insteadOf and pushInsteadOf even
    for a URL, and a fetch of main's tip can tag a commit merged after the
    rehearsal. So gh makes the tag on github.com, at the commit written
    down in step 5, and so the tag that gives a version up too."""
    assert [block.code for block in blocks(GUIDE)
            if "--method POST" in block.code] == [TAG_STEP, (
                "name=vX.Y.Z\n"
                "sha=SHA\n"
                'test -n "$name" && test -n "$sha" &&\n'
                '  ref=$(gh api --hostname github.com "repos/Orhan-Said/htmail/'
                'git/ref/tags/$name" --jq .ref) &&\n'
                '  test "$ref" = "refs/tags/$name" &&\n'
                '  tag=$(gh api --hostname github.com "repos/Orhan-Said/htmail/'
                'commits/refs/tags/$name" --jq .sha) &&\n'
                '  test "$tag" = "$sha" &&\n'
                "  gh api --hostname github.com --method POST "
                "repos/Orhan-Said/htmail/git/refs -f "
                'ref="refs/tags/$name-given-up" -f sha="$sha"\n')]
    text = prose(EACH_RELEASE)
    assert ("7. Tag the commit you wrote down: put its SHA in place of `SHA` "
            "below.") in text
    assert ("If anything was merged after the commit you wrote down, they "
            "print nothing and tag nothing: see what was merged and start "
            "again from step 5.") in text
    assert ("They go to github.com through gh and use no git remote, so no "
            "`origin`, upstream or `insteadOf` setting decides which commit "
            "is tagged or where the tag goes.") in text


# git run as a command: at the start of a line or after a shell
# character or a slash, and then alone or before one. GitHub's own API
# paths, such as git/tags, are not commands.
GIT = re.compile(r"(^|[\s;&|(`/])git($|[\s;&|)<>`])", re.MULTILINE)


def code(text):
    """Each block GitHub shows in text, whatever its fence, and each
    inline span, as tests/markdown_code.py reads them."""
    return [block.code for block in blocks(text)] + spans(text)


def test_no_code_in_the_guide_runs_git():
    """gh makes the tag, and no command needs git: a git remote can be
    redirected by insteadOf. Every block GitHub shows, whatever its fence,
    and every inline span is read."""
    assert [piece for piece in code(GUIDE) if GIT.search(piece)] == []


@pytest.mark.parametrize("text", [
    "~~~\ngit push origin v1\n~~~\n",
    "```sh\ntrue; git tag -d v1\n```\n",
    "Run:\n\n    git fetch\n",
    "Then `git push -d origin v1`.\n",
    "> ```\n> echo $(git rev-parse HEAD)\n> ```\n",
    "```bash\n/usr/bin/git push\n```\n",
    "```bash\ngit\n```\n",
])
def test_the_git_check_reads_every_block_and_span(text):
    assert [piece for piece in code(text) if GIT.search(piece)] != []


@pytest.mark.parametrize("text", [
    "`repos/Orhan-Said/htmail/git/tags`", "`.github/actions`", "`insteadOf`",
    "```bash\ngh api repos/Orhan-Said/htmail/git/refs\n```\n",
])
def test_the_git_check_passes_github_s_git_api_paths(text):
    assert [piece for piece in code(text) if GIT.search(piece)] == []


def test_the_guide_does_not_call_the_main_check_and_the_tag_one_step():
    """main is looked up once, before the two writes, so a merge in
    between does not stop the tag. The tag still names the noted
    commit."""
    text = prose(EACH_RELEASE)
    assert ("They check `main` only once, before the two writes, so a merge "
            "between that check and the tag does not stop it. The tag then "
            "still names the commit you wrote down and rehearsed.") in text
    assert "If anything was merged after it, the commands" not in text


TAG_LOOKUP = ("gh api --hostname github.com repos/Orhan-Said/htmail/commits/"
              "refs/tags/vX.Y.Z --jq .sha\n")
REF_LOOKUP = ("gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/"
              "tags/vX.Y.Z --jq '.ref + \" \" + .object.type + \" \" + "
              ".object.sha'\n")
OBJECT_LOOKUP = ("gh api --hostname github.com repos/Orhan-Said/htmail/git/"
                 "tags/OBJECT --jq '.sha + \" \" + .object.type + \" \" + "
                 ".object.sha'\n")
LOOKUPS = (TAG_LOOKUP, REF_LOOKUP, TAG_LOOKUP, REF_LOOKUP, OBJECT_LOOKUP)


def test_a_failed_or_unclear_tag_step_is_followed_by_a_lookup():
    """The tag object can be made while the tag's POST fails, and the
    tag's POST can succeed with its answer lost. So after either, the
    maintainer looks the tag up, runs step 7 again only when GitHub says
    it is not there, and never moves or deletes it. GitHub's No commit
    found also answers for a tag that names a tree or a blob, and running
    step 7 again then fails each time with Reference already exists, so
    the tag's ref decides. GitHub also answers Not Found for a repository
    it will not show, and an unfinished step 7 can make the tag between
    the lookups, so the ref's answer counts only when a second lookup of
    the commit fails as the first did. That 422 does not tell a tag that
    names no commit from no tag, and either can change after the ref
    lookup, so the ref is looked up once more and has to answer as it
    did the first time, down to the SHA of what the tag names. Each tag
    step 7 makes is annotated, so its ref names a tag object, and only
    what that object names, never the ref alone, lets the version go."""
    codes = [block.code for block in blocks(GUIDE)]
    start = codes.index(TAG_STEP) + 1
    assert codes[start:start + 5] == list(LOOKUPS)
    # After the tag step, step 7 shows each lookup's introduction, its
    # block and its list, and nothing else.
    recovery = step_7_recovery()
    assert [tag for tag, _ in recovery] == ["p", "pre", "ul"] * 5
    assert [shown for tag, shown in recovery if tag == "pre"] == list(LOOKUPS)
    # Found by the judges of a66bc60..c64ab36: each lookup's introduction,
    # which says when to run it, is pinned too.
    assert [shown for tag, shown in recovery if tag == "p"] == [
        ("If they print an error after the lookup, or you cannot tell "
         "whether they finished, such as when the connection dropped, look "
         "the tag up before anything else:"),
        "The tag's ref:",
        ("The tag's commit, once more. GitHub also answers `Not Found (HTTP "
         "404)` for a repository it will not show, and a step 7 that had not "
         "finished may have made the tag since the first lookup:"),
        ("The tag's ref, once more. That error does not tell a tag that "
         "names something other than a commit from no tag, and since the "
         "first ref lookup the tag may have been made or deleted, or come to "
         "name something else:"),
        ("What the tag object names. Each tag step 7 makes is annotated, so "
         "its ref names a tag object, and only that object says which commit "
         "the tag names. Put the SHA the ref's line ends with in place of "
         "`OBJECT`:"),
    ]
    # Each lookup's bullets follow its own block, so none can be read as
    # another lookup's: either commit lookup can find the tag made, only
    # the second ref lookup runs step 7 again, and only it and the tag
    # object's lookup give the version up.
    made = ("If it prints the SHA you wrote down, the tag is made: look for "
            "its run in Actions.")
    assert lookup_bullets() == [[
        made,
        ("If it fails with `No commit found for SHA: refs/tags/vX.Y.Z "
         "(HTTP 422)`, there may be no tag, or a tag that names something "
         "other than a commit. Look up the tag's ref, below, before you do "
         "anything else."),
        ("If it answers anything else, another SHA or another error, do not "
         "run step 7 again, and do not move or delete the tag. Look it up "
         "again once GitHub answers, and if it names another commit, find "
         "out how before you release anything."),
    ], [
        ("If it fails with `Not Found (HTTP 404)`, or prints "
         "`refs/tags/vX.Y.Z` followed by tag, tree or blob and a SHA, write "
         "its answer down, and look the tag's commit up once more, below, "
         "before you do anything else."),
        ("If it answers anything else, do not run step 7 again. Look the tag "
         "up again once GitHub answers."),
    ], [
        made,
        ("If it fails with `No commit found for SHA: refs/tags/vX.Y.Z "
         "(HTTP 422)` again, look the tag's ref up once more, below, before "
         "you do anything else."),
        ("If it answers anything else, do not run step 7 again, and do not "
         "move or delete the tag. Start again from the first lookup once "
         "GitHub answers."),
    ], [
        ("If it fails with `Not Found (HTTP 404)`, as the first ref lookup "
         "did, there is no tag: run step 7 again. A tag object an earlier "
         "attempt made stays unused and does no harm."),
        ("If it prints the same line as the first ref lookup did, down to the "
         "SHA, and the line ends with tree or blob and a SHA, the tag names "
         "something other than a commit. Leave it as it is, find out how it "
         "was made, and release the next version."),
        ("If it prints the same line as the first ref lookup did, down to the "
         "SHA, and the line ends with tag and a SHA, look up what that tag "
         "object names, below, before you do anything else."),
        ("If it answers anything else, or not as the first ref lookup did, "
         "do not run step 7 again, and do not move or delete the tag. Start "
         "again from the first lookup once GitHub answers."),
    ], [
        ("If it prints the SHA you put in, then tree or blob and a SHA, the "
         "tag names something other than a commit. Leave it as it is, find "
         "out how it was made, and release the next version."),
        ("If it prints the SHA you put in, then tag and a SHA, that object "
         "names another tag object. Look that one up the same way, with its "
         "SHA in place of `OBJECT`, and so on through each tag object named "
         "in turn, until one names a tree, a blob or a commit. Then do as "
         "the bullet for that answer says. The workflow looks up at most "
         "five tag objects, so while GitHub's commit lookup finds no commit "
         "for the tag, its run fails the tag check and asks for a re-run. "
         "If a lookup names a tag object you have looked up already, do not "
         "run step 7 again, and do not move or delete the tag. Start again "
         "from the first lookup once GitHub answers."),
        ("If it prints the SHA you put in, then commit and a SHA, the tag "
         "names that commit, though the commit lookups found none. Do not "
         "run step 7 again, and do not move or delete the tag. Start again "
         "from the first lookup later."),
        ("If it answers anything else, do not run step 7 again, and do not "
         "move or delete the tag. Start again from the first lookup once "
         "GitHub answers."),
    ]]
    # Nor does the text between the lookups decide.
    _, alone, after = EACH_RELEASE.split(
        "commits/refs/tags/vX.Y.Z --jq .sha", 2)
    between, _ = after.split("git/ref/tags/vX.Y.Z --jq", 1)
    for part in (alone, between):
        assert "there is no tag" not in prose(part)
        assert "release the next version" not in prose(part)


def shows(element):
    """What GitHub shows of element: a block's exact code, a list's items,
    each as what it shows, or anything else's prose. An element with a
    block in it that prose leaves out, such as a list in a list item,
    shows as its prose and what each such block shows."""
    if element.tag == "pre":
        return element_code(element)
    if element.tag in ("ul", "ol"):
        return [shows(item) for item in elements(element)]
    blocks_in = [shows(block) for block in left_out(element)]
    return ((element_prose(element), blocks_in) if blocks_in
            else element_prose(element))


def step_7_recovery(text=GUIDE):
    """What GitHub shows in step 7 of text after the tag step's block, as
    (tag, shown) for each element in turn: a paragraph's prose, a block's
    exact code, or a list's items, each as what it shows."""
    (step,) = [element for element in walk(render(text))
               if element.tag == "li" and any(
                   child.tag == "pre" and element_code(child) == TAG_STEP
                   for child in elements(element))]
    after = elements(step)
    after = after[[element_code(child) for child in after].index(
        TAG_STEP) + 1:]
    return [(child.tag, shows(child)) for child in after]


def lookup_bullets(text=GUIDE):
    """The bullets GitHub shows under each lookup that follows step 7, in
    order, each as what it shows: its prose, when it holds no block."""
    return [shown for tag, shown in step_7_recovery(text) if tag == "ul"]


def test_the_guide_follows_tag_objects_to_what_they_name():
    """Found by the judges of a66bc60..c64ab36: the workflow looks up at
    most five tag objects, each named by the one before, and the guide
    has to look up as many. Found by the judges of 46ee7f2..f7d52c4: a
    guide that stopped at the fifth gave no way on. Found by the judges
    of f7d52c4..241638a: a guide that gave the version up there was
    wrong, since the workflow looks tag objects up only after GitHub's
    commit lookup finds no commit, so a later run can still release the
    tag. The reader follows the tag objects until one names a tree, a
    blob or a commit, which only the bullet for that answer decides on:
    a tree or a blob gives the version up, as no run can release it, and
    a commit never does. A tag object can never name one already looked
    up, so an answer that does is one to look up again."""
    for job in ("pypi", "github-release"):
        (run,) = [found["run"] for found in JOBS[job]["steps"]
                  if found.get("name") == "Check the tag still names this "
                  "commit"]
        assert run.count('if [ "$depth" = 5 ]; then') == 1
        assert ('failed "it names more than 5 tag objects, each naming the '
                'next"') in run
        assert "Re-run the failed jobs once the lookup works." in run
    tree, tag_bullet, commit, _ = lookup_bullets()[4]
    assert ("until one names a tree, a blob or a commit. Then do as the "
            "bullet for that answer says.") in tag_bullet
    assert "release the next version" not in tag_bullet
    assert "release the next version" not in commit
    assert tree.endswith("and release the next version.")
    assert tag_bullet.endswith(
        "If a lookup names a tag object you have looked up already, do not "
        "run step 7 again, and do not move or delete the tag. Start again "
        "from the first lookup once GitHub answers.")


# The end of step 7, the last bullet under the last lookup, and the
# paragraph after the step.
STEP_7_END = "     answers.\n\nThe workflow refuses the release"


@pytest.mark.parametrize("added", [
    "\n   - Run step 7 again.\n", "   * Run step 7 again.\n",
    "   + Run step 7 again.\n", "    - Run step 7 again.\n",
    "\n   Run step 7 again.\n",
    # Found by the judges of a66bc60..c64ab36: a list, a quote, a heading,
    # a table, a code block or an image inside the last bullet.
    "     - Run step 7 again.\n", "     > Run step 7 again.\n",
    "     ### Run step 7 again.\n",
    "\n     | Run step 7 again. |\n     | --- |\n",
    "\n     ```bash\n     gh release list\n     ```\n",
    "     ![Run step 7 again.](x.png)\n"])
def test_the_bullet_check_reads_what_github_shows_after_a_lookup(added):
    """GitHub shows a bullet after a blank line, a bullet marked with * or
    +, and a bullet indented one space further under the last lookup, a
    paragraph after its list as part of step 7, and a block or an image
    inside a bullet as part of it. The bullet check reads each of them."""
    assert GUIDE.count(STEP_7_END) == 1
    changed = GUIDE.replace(STEP_7_END, "     answers.\n" + added
                            + "\nThe workflow refuses the release")
    assert step_7_recovery(changed) != step_7_recovery(GUIDE)


@pytest.mark.parametrize("found, changed", [
    # Found by the judges of 46ee7f2..f7d52c4: an introduction shown as
    # an image whose alt text is the introduction, an image with no alt
    # text in a bullet, and a struck-out "not" in a bullet.
    ("   The tag's ref:\n", "   ![The tag's ref:](x.png)\n"),
    ("A tag object an earlier", "![](x.png) A tag object an earlier"),
    ("do not run step 7 again. Look the tag up",
     "do ~~not~~ run step 7 again. Look the tag up"),
])
def test_the_recovery_check_reads_images_and_struck_out_text(found, changed):
    """GitHub shows the picture, and a line through struck-out text, so
    step 7 with either in it is not the step 7 the checks pin."""
    assert GUIDE.count(found) == 1
    assert step_7_recovery(GUIDE.replace(found, changed)) != (
        step_7_recovery(GUIDE))


@pytest.mark.parametrize("gap", ["", "\n"])
def test_the_recovery_check_reads_a_checkbox(gap):
    """Found by the judges of f7d52c4..241638a: a checkbox on a bullet
    after a lookup was left out, so a checked box read as an empty one
    and as no box at all. Each reads differently now, in a tight list and
    in a loose one (after a blank line)."""
    bullet = "   - If it fails with `Not Found (HTTP 404)`, as the first ref"
    assert GUIDE.count(bullet) == 1
    found = [repr(step_7_recovery(GUIDE.replace(bullet, gap + bullet.replace(
        "- ", "- " + box, 1)))) for box in ("", "[x] ", "[ ] ")]
    assert len(set(found)) == 3


def run_tag_step(tmp_path, main, status=0, sha=NOTED):
    """The guide's tag step with sha for SHA, run by bash with a stand-in
    gh that answers main's lookup with main and status, and logs each
    call."""
    (block,) = [block.code for block in blocks(GUIDE)
                if "--method POST" in block.code and "git/tags" in block.code]
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$GH_CALLS"\n'
                  'case "$*" in\n'
                  f"  *heads/main*) echo {main}; exit {status} ;;\n"
                  f"  *git/tags*) echo {'2' * 40} ;;\n"
                  "  *) echo '{}' ;;\nesac\n")
    gh.chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    result = subprocess.run(
        ["bash", "-c", block.replace("sha=SHA", f"sha={sha}", 1)],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GH_CALLS": str(calls)},
        capture_output=True, text=True, check=False)
    return result, calls.read_text(encoding="utf-8").splitlines()


LOOKUP = ("api --hostname github.com repos/Orhan-Said/htmail/git/ref/heads/"
          "main --jq .object.sha")


def test_the_tag_step_tags_the_noted_commit_while_main_names_it(tmp_path):
    result, calls = run_tag_step(tmp_path, NOTED)
    assert result.returncode == 0, result.stderr
    assert calls == [
        LOOKUP,
        ("api --hostname github.com --method POST "
         "repos/Orhan-Said/htmail/git/tags -f tag=vX.Y.Z -f "
         f"message=htmail X.Y.Z -f object={NOTED} -f type=commit --jq .sha"),
        ("api --hostname github.com --method POST "
         "repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/vX.Y.Z -f "
         f"sha={'2' * 40}"),
    ]


@pytest.mark.parametrize("main, status, sha", [
    # A commit merged after the rehearsal.
    ("3" * 40, 0, NOTED),
    # A lookup that answered nothing.
    ("", 0, NOTED),
    # A lookup that failed, with no answer or with one.
    ("", 1, NOTED),
    (NOTED, 1, NOTED),
    # No SHA put in, against an empty answer.
    ("", 0, ""),
])
def test_the_tag_step_tags_nothing_unless_main_names_the_noted_commit(
        main, status, sha, tmp_path):
    result, calls = run_tag_step(tmp_path, main, status, sha)
    assert result.returncode != 0
    assert calls == [LOOKUP]
    assert result.stdout == ""


def test_a_rehearsal_names_the_commit_it_stands_for():
    """release.yml stops a run by hand unless main still names the commit
    its sha input names, so a merge after step 5 fails the rehearsal
    instead of rehearsing another commit."""
    # PyYAML reads the bare key on: as the boolean True.
    inputs = RELEASE[True]["workflow_dispatch"]["inputs"]
    assert [name for name, spec in inputs.items() if spec.get("required")
            ] == ["sha"]
    assert [block.code for block in blocks(GUIDE)
            if "gh workflow run" in block.code] == [
        ("gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref "
         "main -f sha=SHA\n")]
    text = prose(REHEARSE)
    assert ("Put the full SHA of the commit you mean to rehearse in place "
            "of `SHA`: before a release, the one you wrote down in step 5 of "
            "*Each release*.") in text
    assert ("The run builds the commit `main` names when it starts, and "
            "stops before it builds anything unless that is the commit "
            "`sha` names, so a merge since you wrote it down fails the run "
            "instead of rehearsing another commit.") in text


REHEARSED = ("gh run list -R github.com/Orhan-Said/htmail --workflow "
             "release.yml --event workflow_dispatch --commit SHA --limit 1 "
             "--json headSha,status,conclusion\n")


def test_the_tag_waits_for_a_passed_rehearsal_of_the_noted_commit():
    codes = [block.code for block in blocks(GUIDE)]
    assert REHEARSED in codes
    assert codes.index(REHEARSED) < codes.index(TAG_STEP)
    text = prose(EACH_RELEASE)
    assert ("rehearse the commit you wrote down, as *Rehearse on TestPyPI* "
            "says, and install the rehearsal wheel. Then look up the latest "
            "rehearsal of that commit, with its SHA in place of `SHA`:"
            ) in text
    assert "Tag only once it shows `completed` and `success`." in text


def test_the_first_tag_waits_for_a_rehearsal_of_the_merged_commit():
    """A tag cannot move once made, so a failure the rehearsal would have
    caught spends a version."""
    rehearse = EACH_RELEASE.index("*Rehearse on TestPyPI*")
    assert rehearse < EACH_RELEASE.index("repos/Orhan-Said/htmail/git/tags")
    assert "first release" in prose(EACH_RELEASE[rehearse - 400:rehearse])


def test_a_re_run_of_a_partly_failed_upload_names_why_pypi_takes_it():
    """The re-run sends the files PyPI already has again. Warehouse answers
    a file with the same name and bytes as a success, before its other
    checks; twine only gets that far because of it."""
    text = prose(FAILURES)
    assert "`_is_duplicate_file`" in text
    assert "`warehouse/forklift/legacy.py`" in text
    assert "If PyPI refuses the re-run of the failed job anyway" in text


def test_the_guide_promises_only_the_retention_the_setup_check_enforces():
    assert "90 days" not in GUIDE
    assert f"at least {sc.MIN_RETENTION_DAYS} days" in prose(FAILURES)


MERGED = ("gh pr view -R github.com/Orhan-Said/htmail PR --json "
          "state,baseRefName,mergeCommit\n")
TESTED = ("gh run list -R github.com/Orhan-Said/htmail --workflow tests.yml "
          "--branch main --event push --commit SHA --limit 1 --json "
          "headSha,status,conclusion\n")


def test_each_release_waits_for_mains_checks_on_the_merged_commit():
    """Until the merge's own tests run appears, the latest run on main is
    one for an earlier commit. So the SHA comes from the pull request, and
    the run is looked up by that SHA."""
    codes = [block.code for block in blocks(GUIDE)]
    assert codes.index(MERGED) < codes.index(TESTED) < codes.index(REHEARSED)
    text = prose(EACH_RELEASE)
    assert "required checks" in text
    assert ("5. Look up the commit the merge made on `main`, with the pull "
            "request's number in place of `PR`:") in text
    assert ("Once it shows the state `MERGED` and the base `main`, write "
            "down its `mergeCommit` `oid`, the full SHA of the commit the "
            "merge made. You rehearse and tag that commit and no other."
            ) in text
    assert ("It lists nothing until that run starts. Once it shows "
            "`completed` and `success`, run the setup check from step 8 of "
            "the setup again.") in text


def test_the_first_release_updates_the_supported_versions():
    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "## Supported versions" in security
    assert "`SECURITY.md`" in EACH_RELEASE
    assert "*Supported versions*" in prose(EACH_RELEASE)


def test_the_rehearsal_install_takes_only_htmail_from_testpypi():
    """Anyone can upload to TestPyPI, so a dependency resolved there could be
    anyone's code. The recipe downloads htmail alone, then installs that
    file, and pipx takes its dependencies from PyPI. python3.12, because the
    python3 macOS ships is 3.9 and htmail needs 3.11 or newer."""
    assert BLOCKS
    for command in BLOCKS:
        assert "--extra-index-url" not in command
    (recipe,) = [command for command in BLOCKS
                 if "test.pypi.org" in command]
    assert recipe.splitlines() == [
        ("python3.12 -m pip download --no-deps --only-binary :all: "
         "--index-url https://test.pypi.org/simple/ --dest rehearsal "
         "htmail==X.Y.Z.devN"),
        ("pipx install --python python3.12 "
         "./rehearsal/htmail-X.Y.Z.devN-py3-none-any.whl"),
    ]


def test_every_python_command_names_a_python_htmail_supports():
    for command in code(GUIDE):
        assert not re.search(r"(^|\s)python3?\s", command), command


def failure(case):
    """The text of one case of *When a release fails*."""
    return prose(FAILURES.split(f"- **{case}**", 1)[1].split("\n- **", 1)[0])


def test_a_failed_tag_stays_and_the_next_version_goes_out():
    """Runs GitHub no longer lists, or a release PyPI deleted, could hide
    that an attempt at a version reached PyPI, so no version is tagged
    twice. Disabling the freeze ruleset, or giving anyone a bypass of it,
    would unfreeze every v* tag, including ones already on PyPI."""
    failed = failure("The build, the checks or the smoke test failed.")
    assert ("Then leave the version's tag where it is, fix the problem "
            "through a pull request, and release the next version as *Each "
            "release* says. A version is never tagged twice.") in failed
    assert "unfreezes every `v*` tag" in failed
    assert "*Bypass list*" not in prose(GUIDE)
    assert "the tag has to go" not in prose(GUIDE)
    assert "failed-tag recipe" not in prose(GUIDE)


def test_a_tag_that_started_no_run_stays_too():
    """GitHub starts no run for some new tags, and answers then as it
    does for a run since deleted, so nothing says whether a pypi job
    started. A setting turned off is fixed in the settings, not by a pull
    request."""
    started = failure("No run started for the tag.")
    assert ("GitHub starts no run for a tag made while Actions or "
            "`release.yml` is off, for a commit without `release.yml`, or for "
            "one whose message asks to skip workflows, such as with "
            "`[skip ci]`.") in started
    assert ("Leave the tag and the freeze as they are, and fix the cause: "
            "turn Actions or `release.yml` back on and run the setup check "
            "again, or merge a pull request that gives `main` a commit with "
            "`release.yml` and a message that does not ask to skip workflows. "
            "Then release the next version.") in started
    assert "fix the cause through a pull request" not in started


def test_nothing_claims_every_new_tag_starts_a_run():
    """GitHub starts none while Actions or release.yml is off, among
    others."""
    assert "always starts" not in prose(GUIDE)
    assert "every pushed tag starts" not in prose(GUIDE)
    assert "every new tag starts" not in prose(GUIDE)


def test_a_rejected_or_cancelled_pypi_job_can_go_out_through_a_re_run():
    """GitHub ends a pypi job rejected at its approval before it starts,
    and that attempt uploads nothing, so the tag stays and a re-run
    releases the same commit. The guide says so where the approval is set
    up, and where a failed pypi job is. Found by the judges of
    0a03612..a050b0d: an earlier attempt of the same run may have uploaded
    files, so the guide no longer says such a job leaves no file."""
    environments = prose(step(5))
    assert ("If you reject the `pypi` job there, it ends before it starts, "
            "and that attempt uploads nothing, but an earlier attempt of the "
            "same run may have.") in environments
    assert ("The tag stays, so to release the same commit, re-run the run as "
            "that case says and approve the new attempt.") in environments
    failed = failure("The `pypi` job failed.")
    assert ("A `pypi` job rejected at its approval, or one whose run was "
            "cancelled before it started, is this case too. That attempt "
            "uploaded nothing, but an earlier attempt of the same run may "
            "have, so go by what PyPI shows, as for any failed `pypi` job."
            ) in failed
    assert "with no file there" not in failed
    # GitHub may offer no re-run of the failed jobs alone after a rejected
    # approval, as after a cancel; a re-run of all jobs uploads nothing new
    # while PyPI has no file.
    assert ("If GitHub offers no *Re-run failed jobs* for a rejected or "
            "cancelled run, *Re-run all jobs* is safe while PyPI has no file "
            "of the version.") in failed


def test_the_guide_says_a_new_tag_runs_the_workflow_only_sometimes():
    """GitHub starts no run for a tag made while Actions or release.yml is
    off, for a commit without release.yml, or for one whose message asks
    to skip workflows. The tag is made through gh, not pushed."""
    intro = prose(GUIDE.split("\n## ", 1)[0])
    assert ("A release is a new tag on GitHub. A new `vX.Y.Z` tag runs "
            "`.github/workflows/release.yml` when GitHub Actions and the "
            "workflow are on, the tagged commit has the workflow, and its "
            "message does not ask to skip workflows.") in intro
    assert ("The run a new tag starts uses the copy of `release.yml` at "
            "the tagged commit") in prose(step(2))
    assert "pushed" not in prose(GUIDE)
    assert "Push the" not in prose(GUIDE)
