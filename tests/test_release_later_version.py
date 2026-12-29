"""release.yml's check that the version is not given up, run as a
runner runs it with a stand-in gh, and the guide's tag that gives a
version up, run by bash with a stand-in gh.

docs/releasing.md gives a version up with its tag plus -given-up, then
releases the next one, and the tag rulesets keep every v* tag, so either
tag marks the version as given up. A re-run of a failed run keeps the
run's tag and commit, so without the check a re-run made after the
version was given up could still upload it. Found by the judges of
f7d52c4..241638a and of fb5a335..0ec0cfd.
"""
import os
import subprocess
import sys

import pytest
import yaml

from tests.markdown_code import blocks
from tests.markdown_prose import sentences
from tests.paths import REPO_ROOT
from tests.workflow_shell import run_step

JOBS = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "release.yml"
                       ).read_text(encoding="utf-8"))["jobs"]
GUIDE = (REPO_ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")
LATER_CHECK = "Check the version is not given up"
TAG_CHECK = "Check the tag still names this commit"
LIST_TAGS = "api --paginate repos/owner/htmail/git/matching-refs/tags/v --jq .[].ref"
# The stand-in gh: it notes its arguments, prints its reply and its
# error, and exits with its status.
STAND_IN = """#!/bin/sh
printf '%s\\n' "$*" >> "$GH_ARGS"
cat "$GH_REPLY"
cat "$GH_ERROR" >&2
exit "$(cat "$GH_STATUS")"
"""


def run_later_check(tmp_path, tag, tags, status=0, error="", reply=None):
    """Runs the pypi job's check for a run of tag, with a stand-in gh
    that lists the ref of each of tags, one a line, as gh api --jq
    .[].ref does, or prints reply when given, prints error to stderr and
    exits with status. Returns the result and gh's arguments, one line
    for each call."""
    (step,) = [step for step in JOBS["pypi"]["steps"]
               if step.get("name") == LATER_CHECK]
    for name in ("bin", "tmp", "out"):
        (tmp_path / name).mkdir()
    (tmp_path / "out" / "reply").write_bytes((
        "".join(f"refs/tags/{name}\n" for name in tags)
        if reply is None else reply).encode("utf-8"))
    (tmp_path / "out" / "error").write_text(error, encoding="utf-8")
    (tmp_path / "out" / "status").write_text(str(status), encoding="utf-8")
    gh = tmp_path / "bin" / "gh"
    gh.write_text(STAND_IN, encoding="utf-8")
    gh.chmod(0o755)
    (tmp_path / "bin" / "python3").symlink_to(sys.executable)
    libraries = {name: os.environ[name] for name in ("LD_LIBRARY_PATH",)
                 if name in os.environ}
    result = run_step(step["run"], {
        "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
        "GH_ARGS": str(tmp_path / "out" / "args"),
        "GH_REPLY": str(tmp_path / "out" / "reply"),
        "GH_ERROR": str(tmp_path / "out" / "error"),
        "GH_STATUS": str(tmp_path / "out" / "status"),
        "TMPDIR": str(tmp_path / "tmp"),
        "GITHUB_REF_NAME": tag,
        "GITHUB_REPOSITORY": "owner/htmail",
        **libraries})
    args = tmp_path / "out" / "args"
    return result, (args.read_text(encoding="utf-8").strip()
                    if args.exists() else "")


def test_the_check_runs_in_the_pypi_job_right_before_the_tag_check():
    """In the pypi job, so a re-run of the job checks again, and before
    the tag check, which stays right before the upload. The
    github-release job runs only after the pypi job uploaded, when the
    version is public, so it has no such check: its re-run has to make
    the release of a version on PyPI. Found by the judges of
    fb5a335..0ec0cfd: after the tag check, the step put a lookup between
    that check and the upload."""
    names = [step.get("name") or step.get("uses")
             for step in JOBS["pypi"]["steps"]]
    assert names[-3:] == [LATER_CHECK, TAG_CHECK,
                          "./.github/actions/pypi-publish"]
    (step,) = [step for step in JOBS["pypi"]["steps"]
               if step.get("name") == LATER_CHECK]
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert LATER_CHECK not in [step.get("name")
                               for step in JOBS["github-release"]["steps"]]


def test_the_check_passes_while_no_later_version_is_tagged(tmp_path):
    """Earlier versions, a pre-release of this one and tags that are no
    version do not count."""
    result, args = run_later_check(tmp_path, "v1.2.3", [
        "v0.9.0", "v1.1.9", "v1.2", "v1.2.2", "v1.2.3", "v1.2.3rc1",
        "v1.2.3.0", "v01.2.2", "vtest", "v"])
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == "No version later than v1.2.3 is tagged.\n"
    assert args == LIST_TAGS


@pytest.mark.parametrize("tag, later", [
    ("v1.2.3", "v1.2.4"), ("v1.2.3", "v1.3"), ("v1.2.3", "v2.0.0rc1"),
    ("v1.2.3", "v1.2.3.1"), ("v1.2.3", "v01.2.4"),
    # Numbers compare as numbers, however long, not as text.
    ("v1.2.9", "v1.2.10"), ("v1.9.9", "v1.10.0"),
    ("v1.2.3", "v1" + "0" * 5000 + ".0"),
    # A pre-release counts by its numbers too.
    ("v1.2.3rc1", "v1.2.4"),
])
def test_the_check_stops_a_run_once_a_later_version_is_tagged(
        tag, later, tmp_path):
    result, args = run_later_check(tmp_path, tag, ["v1.0.0", tag, later])
    assert result.returncode == 1
    assert result.stdout == (
        f"::error::{later} is tagged, a later version than {tag}. A "
        "version is given up by releasing a later one, so this run uploads "
        "nothing: leave it as it is.\n")
    assert args == LIST_TAGS


def test_the_check_names_the_latest_version_tagged(tmp_path):
    result, _ = run_later_check(tmp_path, "v1.2.3",
                                ["v1.10.0", "v1.2.3", "v1.9.0", "v1.4.0"])
    assert result.returncode == 1
    assert result.stdout.startswith("::error::v1.10.0 is tagged, ")


def test_a_failed_tag_list_is_a_lookup_to_retry(tmp_path):
    """gh's error is escaped as the tag check escapes it: a workflow
    command is one line."""
    result, args = run_later_check(tmp_path, "v1.2.3", ["v9.0.0"], status=1,
                                   error="gh: x%\r\n::notice::y\n")
    assert result.returncode == 1
    assert result.stdout == (
        "::error::Could not list the v* tags on GitHub, so this run cannot "
        "tell whether a version later than v1.2.3 is tagged: gh: "
        "x%25%0D%0A::notice::y. Re-run the failed jobs once the lookup "
        "works.\n")
    assert args == LIST_TAGS


# Found by the judges of fb5a335..0ec0cfd: gh can succeed with a list
# that is empty or partial, or with something that is no list, and the
# check took it as a list of every v* tag. The tag check after this one
# looks the run's own tag up, so a list without it is incomplete. Found by
# the judges of 0ec0cfd..0a03612: the run's tag may also be gone, and
# since this check runs first, the tag check's "do not create it again"
# never ran, so this check says it too.
@pytest.mark.parametrize("reply", [
    "", "refs/tags/v1.0.0\n", "refs/tags/v1.2.30\n",
    "refs/tags/v1.2.3-given-up\n", "refs/tags/v1.2.3rc1\n",
    # A line separator other than a newline is part of one ref's name.
    "refs/tags/v0.0.1\u2028refs/tags/v1.2.3\n",
    "refs/tags/v0.0.1\x85refs/tags/v1.2.3\n",
])
def test_a_tag_list_without_the_run_s_tag_is_a_lookup_to_retry_or_a_gone_tag(
        reply, tmp_path):
    result, args = run_later_check(tmp_path, "v1.2.3", [], reply=reply)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::GitHub's list of the v* tags does not hold v1.2.3, so "
        "this run cannot tell whether the version is given up. Either the "
        "lookup was incomplete, or v1.2.3 is gone from GitHub. If GitHub no "
        "longer shows v1.2.3, the tag rulesets should have kept it from "
        "being deleted: do not create it again, find out how it was "
        "deleted, and release the next version. Otherwise re-run the failed "
        "jobs once the lookup works.\n")
    assert args == LIST_TAGS


def test_a_gone_tag_s_name_is_escaped_in_each_place(tmp_path):
    """The run's tag stands three times in the missing-tag error, each
    escaped as the other errors escape it."""
    result, _ = run_later_check(tmp_path, "v1.2.3%", [], reply="")
    assert result.returncode == 1
    assert result.stdout.count("v1.2.3%25") == 3
    assert result.stdout.count("%") == 3


@pytest.mark.parametrize("line, shown", [
    ("null", "null"), ("", ""), ("[]", "[]"), ("<html>", "<html>"),
    ("refs/tags/w9.9.9", "refs/tags/w9.9.9"),
    ("refs/heads/v9.0.0", "refs/heads/v9.0.0"),
    ("tags/v9.0.0", "tags/v9.0.0"), (" refs/tags/v9.0.0", " refs/tags/v9.0.0"),
    ("x%\r::notice::y", "x%25%0D::notice::y"),
])
def test_a_tag_list_with_a_line_that_is_no_v_tag_is_a_lookup_to_retry(
        line, shown, tmp_path):
    result, args = run_later_check(
        tmp_path, "v1.2.3", [],
        reply=f"refs/tags/v1.0.0\n{line}\nrefs/tags/v1.2.3\n")
    assert result.returncode == 1
    assert result.stdout == (
        "::error::GitHub's list of the v* tags has a line that is no v* "
        f'tag, "{shown}", so this run cannot tell whether a later version '
        "is tagged. Re-run the failed jobs once the lookup works.\n")
    assert args == LIST_TAGS


def test_the_check_reads_a_tag_list_whose_lines_end_in_crlf(tmp_path):
    """gh on the runner is not pinned, so a line may end with a carriage
    return and a newline, as the tag check allows too."""
    reply = "refs/tags/v1.0.0\r\nrefs/tags/v1.2.3\r\n"
    result, _ = run_later_check(tmp_path, "v1.2.3", [], reply=reply)
    assert (result.returncode, result.stdout) == (
        0, "No version later than v1.2.3 is tagged.\n")
    (tmp_path / "later").mkdir()
    result, _ = run_later_check(tmp_path / "later", "v1.2.3", [],
                                reply=reply + "refs/tags/v1.2.4\r\n")
    assert result.stdout.startswith("::error::v1.2.4 is tagged, ")


@pytest.mark.parametrize("tag", ["vtest", "v", "1.2.3", "v%0A1"])
def test_a_run_whose_tag_is_no_version_uploads_nothing(tag, tmp_path):
    result, args = run_later_check(tmp_path, tag, [tag])
    assert result.returncode == 1
    assert result.stdout == (
        "::error::This run's tag is not v and a version, so it cannot tell "
        "whether a later version is tagged.\n")
    assert args == ""


# Found by the judges of fb5a335..0ec0cfd: until the next version was
# tagged, nothing kept a re-run, or a late approval, of a given-up
# version's run from uploading it.
def test_a_tag_that_gives_the_version_up_stops_the_run(tmp_path):
    """The tag v<version>-given-up, which the tag rulesets keep as they
    keep every v* tag, gives the version up as soon as it is made."""
    result, args = run_later_check(tmp_path, "v1.2.3",
                                   ["v1.0.0", "v1.2.3", "v1.2.3-given-up"])
    assert result.returncode == 1
    assert result.stdout == (
        "::error::v1.2.3-given-up is tagged, so v1.2.3 is given up and this "
        "run uploads nothing: leave it as it is.\n")
    assert args == LIST_TAGS


def test_only_the_run_s_own_give_up_tag_stops_it(tmp_path):
    result, _ = run_later_check(tmp_path, "v1.2.3", [
        "v1.2.2-given-up", "v1.2.3", "v1.2.3-given-upx", "v1.2.3-given-up-",
        "v1.2.3rc1-given-up"])
    assert (result.returncode, result.stdout) == (
        0, "No version later than v1.2.3 is tagged.\n")


def test_a_give_up_tag_is_named_before_a_later_version(tmp_path):
    result, _ = run_later_check(tmp_path, "v1.2.3",
                                ["v1.2.3", "v2.0.0", "v1.2.3-given-up"])
    assert result.stdout.startswith("::error::v1.2.3-given-up is tagged, ")


# Found by the judges of fb5a335..0ec0cfd: the guide said the next
# version has to be later than every version tagged, while the check
# lets a tag that reads as the same version through, either way round.
@pytest.mark.parametrize("tag, other", [
    ("v2.0.0", "v2-test"), ("v2-test", "v2.0.0"), ("v1.2.3", "v01.2.3"),
    ("v1.2.3", "v1.2.3rc1"), ("v1.2.3rc1", "v1.2.3")])
def test_a_tag_that_reads_as_the_same_version_stops_neither_run(
        tag, other, tmp_path):
    result, _ = run_later_check(tmp_path, tag, [tag, other])
    assert (result.returncode, result.stdout) == (
        0, f"No version later than {tag} is tagged.\n")


def test_the_guide_says_how_the_check_reads_a_version():
    failures = " ".join(GUIDE.split("## When a release fails", 1)[1].split())
    assert ("The check reads a tag's version from the digits and dots right "
            "after its `v`, a missing number as 0, so `v2-test` reads as "
            "2.0.0. The next version has to be later than every version read "
            "that way, a mistyped one included, or its run uploads nothing "
            "too. A tag that reads as the same version, as `v2-test` does "
            "beside `v2.0.0`, is not later, so neither stops the other's run. "
            "Of those, a give-up tag stops only the runs of the one tag it "
            "extends: `v2.0.0-given-up` stops those of `v2.0.0`, not those of "
            "`v2-test`.") in failures


# Found by the judges of 0ec0cfd..0a03612: the guide named the give-up tag
# vX.Y.Z-given-up, while the check looks for the run's own tag, letter for
# letter, with -given-up after it, so v1.2.3-given-up never stopped a run
# of v1.2.3rc1.
@pytest.mark.parametrize("tag, tags, stopped", [
    ("v2.0.0rc1", ["v2.0.0rc1", "v2.0.0-given-up"], False),
    ("v2.0.0rc1", ["v2.0.0rc1", "v2.0.0rc1-given-up"], True),
    ("v2-test", ["v2-test", "v2.0.0", "v2.0.0-given-up"], False),
    ("v2.0.0", ["v2.0.0", "v2-test", "v2-test-given-up"], False),
    ("v2.0.0", ["v2.0.0", "v2.0.0-given-up"], True)])
def test_a_give_up_tag_stops_only_the_runs_of_its_own_tag(
        tag, tags, stopped, tmp_path):
    result, _ = run_later_check(tmp_path, tag, tags)
    assert result.returncode == (1 if stopped else 0)
    assert result.stdout.startswith(f"::error::{tag}-given-up is tagged, ") is (
        stopped)


def test_the_guide_gives_a_version_up_with_a_tag():
    """A version given up after a failed build, check or smoke test, or a
    rejected pypi job, is given up with its tag v<version>-given-up, made
    once no run for it is running or waiting, and the guide says so."""
    failures = " ".join(GUIDE.split("## When a release fails", 1)[1].split())
    assert ("Otherwise give the version up before you fix anything. If a "
            "run for it is still running or waiting for approval, cancel "
            "it, and wait until Actions shows it as finished. Then tag the "
            "commit you wrote down in step 5 with the version's own tag "
            "plus -given-up, letter for letter: put the version's tag in "
            "place of `vX.Y.Z` on the first line below and the commit's SHA "
            "in place of `SHA` on the second. The command takes the tag from "
            "that one line for its lookups and the give-up tag. For a "
            "release candidate tagged `v2.0.0rc1`, that makes "
            "`v2.0.0rc1-given-up`, and `v2.0.0-given-up` would not stop its "
            "runs. From then on no run for this version uploads to PyPI, a "
            "re-run included, and the new tag starts no run of its own."
            ) in failures
    assert "as `vX.Y.Z-given-up`:" not in failures
    assert "has to be later than every version tagged so far" not in failures
    assert "Until then, do not re-run its jobs." not in failures
    overview, _ = GUIDE.split("## When a release fails", 1)
    assert ("Before that check, the PyPI job also checks that the version is "
            "not given up: that the run's own tag plus -given-up, such as "
            "`vX.Y.Z-given-up` for `vX.Y.Z`, is not tagged, and that no later "
            "version is tagged.") in " ".join(overview.split())


NOTED = "1" * 40


def ref_lookup(name):
    """gh's arguments when the give-up step looks name's tag up."""
    return ("api --hostname github.com repos/Orhan-Said/htmail/git/ref/"
            f"tags/{name} --jq .ref")


def tag_lookup(name):
    """gh's arguments when the give-up step looks name's commit up."""
    return ("api --hostname github.com repos/Orhan-Said/htmail/commits/"
            f"refs/tags/{name} --jq .sha")


def give_up_block():
    (block,) = [block.code for block in blocks(GUIDE)
                if "given-up" in block.code]
    return block


def run_give_up(tmp_path, tagged, status=0, sha=NOTED, name="v1.2.3",
                found=0):
    """The guide's give-up step with name for vX.Y.Z and sha for SHA, run
    by bash with a stand-in gh that logs each call. It answers the
    lookup of the version's commit with tagged and status, and the
    lookup of its tag, when found is 0, with the ref of the name GitHub
    is asked for: as gh does, it cuts the path at a #, and what follows a
    ? is a query, not part of the name. With found 1, that lookup fails,
    as for a tag GitHub does not have."""
    block = give_up_block().replace("name=vX.Y.Z", f"name={name}", 1)
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$GH_CALLS"\n'
                  'case "$4" in\n'
                  "  */git/ref/tags/*)\n"
                  f"    test {found} = 0 || exit {found}\n"
                  '    path=${4%%#*}; path=${path%%\\?*}\n'
                  '    echo "refs/tags/${path#*/git/ref/tags/}" ;;\n'
                  f"  */commits/refs/tags/*) echo {tagged}; exit {status} ;;\n"
                  "  *) echo '{}' ;;\nesac\n")
    gh.chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    result = subprocess.run(
        ["bash", "-c", block.replace("sha=SHA", f"sha={sha}", 1)],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GH_CALLS": str(calls)},
        capture_output=True, text=True, check=False)
    return result, calls.read_text(encoding="utf-8").splitlines()


# Found by the judges of 0ec0cfd..0a03612: the give-up step made a tag no
# one can move or delete on whatever SHA and version were typed, so a
# mistyped version gave the wrong release up for good. Found by the judges
# of 0a03612..a050b0d: it took the version's tag in two places, so it
# could look one tag up and give another up.
@pytest.mark.parametrize("name", ["v1.2.3", "v2.0.0rc1", "v2-test"])
def test_the_give_up_tag_is_made_on_the_commit_the_version_s_tag_names(
        name, tmp_path):
    result, calls = run_give_up(tmp_path, NOTED, name=name)
    assert result.returncode == 0, result.stderr
    assert calls == [
        ref_lookup(name),
        tag_lookup(name),
        ("api --hostname github.com --method POST "
         "repos/Orhan-Said/htmail/git/refs -f "
         f"ref=refs/tags/{name}-given-up -f sha={NOTED}")]


def test_the_give_up_step_takes_the_version_s_tag_once():
    block = give_up_block()
    assert block.count("vX.Y.Z") == 1
    assert block.split("\n", 1)[0] == "name=vX.Y.Z"


@pytest.mark.parametrize("tagged, status", [
    # The version's tag names another commit.
    ("2" * 40, 0),
    # A lookup that answered nothing, or failed.
    ("", 0), ("", 1), (NOTED, 1),
])
def test_the_give_up_step_makes_nothing_unless_the_tag_names_the_commit(
        tagged, status, tmp_path):
    result, calls = run_give_up(tmp_path, tagged, status)
    assert result.returncode != 0
    assert calls == [ref_lookup("v1.2.3"), tag_lookup("v1.2.3")]


# Found by the judges of a050b0d..fd07b06: gh cuts a name at a #, and
# GitHub reads what follows a ? as a query, so v1#x was looked up as v1,
# and the tag v1#x-given-up, which stops no run, was made when v1 named
# the noted commit.
@pytest.mark.parametrize("name", ["v1#x", "v1.2.3#files", "v1.2.3?x=1"])
def test_the_give_up_step_makes_nothing_for_a_name_gh_reads_as_another(
        name, tmp_path):
    result, calls = run_give_up(tmp_path, NOTED, name=name)
    assert result.returncode != 0
    assert calls == [ref_lookup(name)]


def test_the_give_up_step_makes_nothing_for_a_tag_github_does_not_have(
        tmp_path):
    result, calls = run_give_up(tmp_path, NOTED, found=1)
    assert result.returncode != 0
    assert calls == [ref_lookup("v1.2.3")]


@pytest.mark.parametrize("name, sha", [("v1.2.3", ""), ("", NOTED)])
def test_the_give_up_step_looks_nothing_up_without_a_tag_and_a_sha(
        name, sha, tmp_path):
    result, calls = run_give_up(tmp_path, NOTED, sha=sha, name=name)
    assert result.returncode != 0
    assert calls == []


def test_the_guide_says_the_give_up_step_checks_the_version_s_tag():
    failures = " ".join(GUIDE.split("## When a release fails", 1)[1].split())
    assert ("put the version's tag in place of `vX.Y.Z` on the first line "
            "below and the commit's SHA in place of `SHA` on the second. The "
            "command takes the tag from that one line for its lookups and "
            "the give-up tag.") in failures
    assert "check the tag and the SHA you put in before you run it again" \
        not in failures


def give_up_sentences():
    """The sentences of the give-up step's text before its command, as
    GitHub shows them."""
    shown = [sentence.prose for sentence in sentences(GUIDE)]
    start = next(at for at, text in enumerate(shown)
                 if text.startswith("Otherwise give the version up"))
    end = next(at for at, text in enumerate(shown)
               if text.startswith("Then leave the version's tag"))
    return shown[start:end]


# What the guide says to do for each answer of the give-up command, from
# its check on: an empty answer or a 422 made nothing and is not run
# again, and any other failure is.
GIVE_UP_ANSWERS = [
    # Found by the judges of a050b0d..fd07b06: gh cut v1#x at its #.
    ("The command first looks up the version's tag, and goes on only if "
     "GitHub answers with that very tag, since gh cuts a name at a # or a "
     "question mark and would look up a shorter one."),
    ("It then looks up the commit the tag names, and makes the give-up tag "
     "only if that is the commit you put in."),
    # Found by the judges of 0a03612..a050b0d: a tag GitHub finds no
    # commit for makes the lookup fail with a 422, not print nothing, and
    # the guide sent that failure to be run again and again.
    ("If it prints nothing, or fails with `Not Found (HTTP 404)` or `No "
     "commit found for SHA: refs/tags/vX.Y.Z (HTTP 422)`, it made nothing, "
     "and running it again changes nothing: check the tag and the SHA you "
     "put in."),
    ("If both are right, there is no such tag, the tag names another commit "
     "or something other than a commit, or its name holds a # or a question "
     "mark, which the command cannot give up."),
    ("Do not run step 7 or make any other tag for this version, not even "
     "when there is no such tag, and move or delete none."),
    ("Do not re-run any run of this version, and find out how before you "
     "release anything."),
    "Once the next version is tagged, no run of this one uploads.",
    ("If the command fails in any other way, or you cannot tell whether it "
     "finished, run it again until it prints the new tag or GitHub answers "
     "that the reference already exists."),
]


def test_the_guide_says_what_to_do_for_each_answer_of_the_give_up_step():
    shown = give_up_sentences()
    start = shown.index(GIVE_UP_ANSWERS[0])
    assert shown[start:] == GIVE_UP_ANSWERS


# Found by the judges of a050b0d..fd07b06: the give-up step sent a lookup
# that found no tag to step 7's lookups, whose last answer for no tag is
# to run step 7 again, which tags the version being given up and starts
# a release run of it.
def test_the_give_up_step_never_sends_you_to_step_7():
    assert [text for text in give_up_sentences()
            if "step 7" in text or "Each release" in text] == [
        ("Do not run step 7 or make any other tag for this version, not "
         "even when there is no such tag, and move or delete none.")]
