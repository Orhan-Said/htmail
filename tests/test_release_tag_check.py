"""release.yml's tag check, run as a runner runs it with a stand-in gh.

Each upload job checks, right before it uploads, that the tag it was
started by still names the commit the run built. These tests run that
step's script against every answer gh can give: the built commit, another
commit, a tag that is gone, a tag that names no commit, and lookups that
failed.
"""
import os
import sys

import pytest
import yaml

from tests.paths import REPO_ROOT
from tests.workflow_shell import run_step

JOBS = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "release.yml"
                       ).read_text(encoding="utf-8"))["jobs"]
TAG_CHECK = "Check the tag still names this commit"
BUILT = "a" * 40
# How gh api --include ends its status line, then each header and the
# blank line after them. gh 2.96.0 does "gh"; another gh, or a proxy in
# between, may end every line with a newline, or every line with a
# carriage return and a newline.
FRAMINGS = {"gh": ("\n", "\r\n"), "lf": ("\n", "\n"),
            "crlf": ("\r\n", "\r\n")}
# The stand-in gh: it notes its arguments and what TMPDIR holds, then
# prints the reply run_tag_check wrote for the endpoint it was asked, or
# its reply-again on a later call to that endpoint, if there is one. A
# tag object's reply is named after the object's SHA.
STAND_IN = """#!/bin/sh
printf '%s\\n' "$*" >> "$GH_ARGS"
ls "$TMPDIR" > "$GH_TEMP"
args="$*"
case "$args" in
  *" repos/owner/htmail/commits/refs/tags/"*) reply=commits ;;
  *" repos/owner/htmail/git/ref/tags/"*) reply=ref ;;
  *" repos/owner/htmail/git/tags/"*)
    object=${args#*/git/tags/}
    reply=object-${object%% *} ;;
  *) reply=none ;;
esac
calls=$(($(cat "$GH_REPLIES/$reply.calls" 2>/dev/null || echo 0) + 1))
echo "$calls" > "$GH_REPLIES/$reply.calls"
if [ "$calls" -gt 1 ] && [ -f "$GH_REPLIES/$reply-again.out" ]; then
  reply=$reply-again
fi
if [ ! -f "$GH_REPLIES/$reply.out" ]; then
  echo "stand-in gh: no answer for: $*" >&2
  exit 99
fi
cat "$GH_REPLIES/$reply.out"
cat "$GH_REPLIES/$reply.err" >&2
exit "$(cat "$GH_REPLIES/$reply.status")"
"""


def run_tag_check(job, tmp_path, answer, code="200 OK", status=0, error="",
                  framing="gh", ref=None, again=None, ref_again=None,
                  objects=None):
    """Runs the job's tag check the way a runner does, with a stand-in gh
    that answers as gh api --include does: the status line, a header and
    a blank line, ended as framing says, then answer. It prints error to
    stderr and exits with status. With no code it prints no status line
    or headers, as when no answer came. ref, an (answer, code, status,
    error), is its reply to a lookup of the tag's ref; without it that
    lookup fails. again, the same, is its reply to a second lookup of the
    tag's commit, and ref_again to a second lookup of its ref; without
    them those lookups get the first ones' replies. objects maps a tag
    object's SHA to the reply to a lookup of that object; a lookup of any
    other object fails. The
    stand-in also lists TMPDIR, tmp_path/tmp, while it runs. python3 is the one running the tests. args holds one line for
    each call."""
    (step,) = [step for step in JOBS[job]["steps"]
               if step.get("name") == TAG_CHECK]
    for name in ("bin", "tmp", "out", "replies"):
        (tmp_path / name).mkdir(parents=True)
    write_reply(tmp_path / "replies" / "commits", answer, code, status, error,
                framing)
    if ref is not None:
        write_reply(tmp_path / "replies" / "ref", *ref, framing)
    if again is not None:
        write_reply(tmp_path / "replies" / "commits-again", *again, framing)
    if ref_again is not None:
        write_reply(tmp_path / "replies" / "ref-again", *ref_again, framing)
    for sha, reply in (objects or {}).items():
        write_reply(tmp_path / "replies" / f"object-{sha}", *reply, framing)
    gh = tmp_path / "bin" / "gh"
    gh.write_text(STAND_IN, encoding="utf-8")
    gh.chmod(0o755)
    (tmp_path / "bin" / "python3").symlink_to(sys.executable)
    result = run_step(step["run"], tag_check_env(tmp_path))
    args = (tmp_path / "out" / "args").read_text(encoding="utf-8")
    return result, args.strip()


def write_reply(stem, answer, code, status, error, framing):
    """Writes what the stand-in gh prints for one endpoint: stem.out on
    stdout, stem.err on stderr, and stem.status as its exit status."""
    line_end, header_end = FRAMINGS[framing]
    head = (f"HTTP/2.0 {code}{line_end}Content-Type: application/json; "
            f"charset=utf-8{header_end}{header_end}") if code else ""
    stem.with_suffix(".out").write_bytes((head + answer + "\n").encode())
    stem.with_suffix(".err").write_bytes(error.encode())
    stem.with_suffix(".status").write_text(str(status), encoding="utf-8")


def tag_check_env(tmp_path):
    """The tag check's environment in run_tag_check: a runner's, with the
    stand-in gh first on PATH. It keeps the LD_LIBRARY_PATH the tests run
    with, which the python3 that runs them may need to start."""
    libraries = {name: os.environ[name] for name in ("LD_LIBRARY_PATH",)
                 if name in os.environ}
    return {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
            "GH_ARGS": str(tmp_path / "out" / "args"),
            "GH_TEMP": str(tmp_path / "out" / "temp"),
            "GH_REPLIES": str(tmp_path / "replies"),
            "TMPDIR": str(tmp_path / "tmp"),
            "GITHUB_SHA": BUILT,
            "GITHUB_REF_NAME": "v1.2.3",
            "GITHUB_REPOSITORY": "owner/htmail",
            **libraries}


def test_the_tag_check_s_python3_keeps_the_runner_s_library_path(
        tmp_path, monkeypatch):
    """setup-python's Linux builds find libpython through the
    LD_LIBRARY_PATH it sets. Without it the python3 run_tag_check links
    cannot start, and a tag that is gone reads as a failed lookup."""
    monkeypatch.setenv("LD_LIBRARY_PATH", "/runner/python/lib")
    assert tag_check_env(tmp_path)["LD_LIBRARY_PATH"] == "/runner/python/lib"
    monkeypatch.delenv("LD_LIBRARY_PATH")
    assert "LD_LIBRARY_PATH" not in tag_check_env(tmp_path)


@pytest.mark.parametrize("job", ["pypi", "github-release"])
def test_the_tag_check_passes_while_the_tag_names_the_built_commit(
        job, tmp_path):
    result, args = run_tag_check(job, tmp_path, BUILT)
    assert result.returncode == 0, result.stdout + result.stderr
    # refs/tags/ peels an annotated tag to its commit; tags/ alone does not.
    assert args == ("api --include repos/owner/htmail/commits/refs/tags/"
                    "v1.2.3 --jq .sha")


@pytest.mark.parametrize("job", ["pypi", "github-release"])
def test_the_tag_check_stops_a_run_whose_tag_has_moved(job, tmp_path):
    moved = "b" * 40
    result, _ = run_tag_check(job, tmp_path, moved)
    assert result.returncode == 1
    assert f"v1.2.3 now names {moved}, but this run built {BUILT}" in (
        result.stdout)
    # The freeze keeps a tag from being pushed again, and a failed tag
    # means the next version.
    assert ("The tag rulesets should keep a tag from moving: leave it as it "
            "is, find out how it moved, and release the next version."
            ) in result.stdout
    assert "Push the tag again" not in result.stdout
    # The push that moved the tag starts a run for the new commit, unless
    # GitHub started none for it.
    assert (f"Moving it may have started a release run for {moved}: look "
            "for one in Actions and cancel it.") in result.stdout


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("answer, shown", [
    ("::notice::injected", "::notice::injected"),
    ("B" * 40, "B" * 40),
    ("b" * 39, "b" * 39),
    ("", ""),
    ("b" * 40 + "\n::warning::100%\r", "b" * 40 + "%0A::warning::100%25%0D"),
])
def test_the_tag_check_takes_only_a_commit_sha_from_the_lookup(
        job, answer, shown, tmp_path):
    """A lookup that worked but answered anything but 40 lowercase hex
    digits is a failed lookup, and its answer is escaped like gh's errors,
    so no part of it can start a workflow command of its own."""
    result, _ = run_tag_check(job, tmp_path, answer)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f'tell whether it still names {BUILT}: the answer "{shown}" is not '
        "a commit SHA. Re-run the failed jobs once the lookup works.\n")


# What gh 2.96.0 printed to stdout, with --jq .sha, when GitHub was asked
# for a tag that did not exist, v9.9.9, in a throwaway repository on
# 2026-12-06. Its stderr was "gh: <message> (HTTP 422)". GONE is the
# same answer for the tag these tests release.
CAPTURED = ('{"message":"No commit found for SHA: refs/tags/v9.9.9",'
            '"documentation_url":"https://docs.github.com/rest/commits/'
            'commits#get-a-commit","status":"422"}')
GONE = CAPTURED.replace("v9.9.9", "v1.2.3")
UNPROCESSABLE = "422 Unprocessable Entity"
# What gh 2.96.0 printed to stdout, with --include, when GitHub was asked
# on 2026-12-06 for git/ref/tags/v999.999.999 in git/git, a tag it does
# not have. Its stderr was "gh: Not Found (HTTP 404)". A ref that exists
# gives 200, and REF_JQ prints the ref, then the type and SHA of what it
# names: on 2026-12-08 a throwaway repository's tag that names a tree gave
# "refs/tags/v0.0.2 tree 7e05b860e0f40bafac2844b8648608cfb75dd9a2".
NOT_FOUND = ('{"message":"Not Found","documentation_url":'
             '"https://docs.github.com/rest/git/refs#get-a-reference",'
             '"status":"404"}')
ABSENT = (NOT_FOUND, "404 Not Found", 1, "gh: Not Found (HTTP 404)\n")
PRESENT = ("refs/tags/v1.2.3 tree " + "c" * 40, "200 OK", 0, "")
REF_JQ = '.ref + " " + .object.type + " " + .object.sha'
COMMITS_ARGS = ("api --include repos/owner/htmail/commits/refs/tags/v1.2.3 "
                "--jq .sha")
REF_ARGS = f"api --include repos/owner/htmail/git/ref/tags/v1.2.3 --jq {REF_JQ}"
NOT_THE_REF = "is not refs/tags/v1.2.3 with the tag object, tree or blob it names"
# The lookups before the check says a tag is gone or names no commit: the
# commit, the ref, then each once more.
FOUR_LOOKUPS = [COMMITS_ARGS, REF_ARGS, COMMITS_ARGS, REF_ARGS]


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("error", [
    "gh: No commit found for SHA: refs/tags/v1.2.3 (HTTP 422)\n",
    "gh: HTTP 422: No commit found for SHA: refs/tags/v1.2.3\n",
    "",
])
def test_the_tag_check_stops_a_run_whose_tag_is_gone(job, error, tmp_path):
    """GitHub answers a lookup of a tag that is gone with HTTP 422 and the
    message No commit found, as gh 2.96.0 showed for a missing tag on
    2026-12-06 (CAPTURED). A tag that names a tree or a blob gets the same
    answer, so the check then looks the ref itself up, and only its 404
    Not Found, with the same 422 and the same 404 to second lookups of the
    commit and the ref, means gone. The check reads the status line and the answer's JSON, not how
    gh words its error."""
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error=error, ref=ABSENT)
    assert result.returncode == 1
    assert args.splitlines() == FOUR_LOOKUPS
    assert ("::error::v1.2.3 is gone from GitHub, but this run built "
            f"{BUILT}. The tag rulesets should keep a tag from being "
            "deleted: do not create it again, find out how it was deleted, "
            "and release the next version.") in result.stdout
    assert "now names" not in result.stdout


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("code, answer, error", [
    ("502 Bad Gateway", '{"message":"Server Error"}',
     "gh: Server Error (HTTP 502)"),
    ("404 Not Found", '{"message":"Not Found"}', "gh: Not Found (HTTP 404)"),
    # GitHub's message under any other status, or quoted by a proxy.
    ("502 Bad Gateway", GONE,
     "gh: No commit found for SHA: refs/tags/v1.2.3 (HTTP 502)"),
    ("404 Not Found", GONE,
     "gh: No commit found for SHA: refs/tags/v1.2.3 (HTTP 404)"),
    ("502 Bad Gateway", "<p>No commit found for SHA: refs/tags/v1.2.3</p>",
     "invalid character '<' looking for beginning of value"),
    # A 422 whose message is not exactly that one.
    (UNPROCESSABLE,
     '{"message":"Proxy: No commit found for SHA: refs/tags/v1.2.3"}',
     "gh: Proxy: No commit found for SHA: refs/tags/v1.2.3 (HTTP 422)"),
    (UNPROCESSABLE,
     '{"message":"No commit found for SHA: refs/tags/v1.2.30"}',
     "gh: No commit found for SHA: refs/tags/v1.2.30 (HTTP 422)"),
    (UNPROCESSABLE,
     '{"message":"No commit found for SHA: refs/tags/v1.2.3\\n"}',
     "gh: No commit found for SHA: refs/tags/v1.2.3 (HTTP 422)"),
    (UNPROCESSABLE, GONE + '{"message":"x"}', "gh: x (HTTP 422)"),
    (UNPROCESSABLE, '"No commit found for SHA: refs/tags/v1.2.3"',
     "gh: HTTP 422"),
    # No answer at all, whatever gh says.
    (None, "", "gh: No commit found for SHA: refs/tags/v1.2.3 (HTTP 422)"),
])
def test_the_tag_check_tells_a_failed_lookup_from_a_tag_that_is_gone(
        job, code, answer, error, tmp_path):
    """Only HTTP 422 with exactly GitHub's message for this tag leads on to
    the lookups that can say the tag is gone: its ref, then its commit and
    its ref once more. A 404 here means the repository could not be read, a 5xx that GitHub or
    a proxy failed, and any other answer is a lookup to retry, so none of
    them tells the maintainer to give up the version."""
    result, _ = run_tag_check(job, tmp_path, answer, code=code, status=1,
                              error=error + "\n")
    assert result.returncode == 1
    assert ("::error::Could not look up v1.2.3 on GitHub, so this run "
            f"cannot tell whether it still names {BUILT}: {error}. Re-run "
            "the failed jobs once the lookup works.") in result.stdout
    assert "gone" not in result.stdout


@pytest.mark.parametrize("job", ["pypi", "github-release"])
def test_the_tag_check_keeps_gh_s_error_in_one_annotation(job, tmp_path):
    """gh joins the errors of an API answer with newlines, and a workflow
    command is one line. Each %, carriage return and newline in gh's
    message is escaped as the format requires, so no part of it can start
    a command of its own."""
    error = ("gh: Validation Failed (HTTP 422)\ngh: 100% sure\r\n"
             "::notice::injected\n")
    result, _ = run_tag_check(job, tmp_path, '{"message":"x"}',
                              code=UNPROCESSABLE, status=1, error=error)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: gh: Validation Failed "
        "(HTTP 422)%0Agh: 100%25 sure%0D%0A::notice::injected. Re-run the "
        "failed jobs once the lookup works.\n")


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("answer, code, status", [
    (BUILT, "200 OK", 0), ("b" * 40, "200 OK", 0),
    ('{"message":"x"}', UNPROCESSABLE, 1), (GONE, UNPROCESSABLE, 1)])
@pytest.mark.parametrize("ref", [
    ABSENT, PRESENT, ("refs/tags/v1.2.3 tag " + "c" * 40, "200 OK", 0, "")])
def test_the_tag_check_keeps_gh_s_answer_in_tmpdir_and_removes_it(
        job, answer, code, status, ref, tmp_path):
    run_tag_check(job, tmp_path, answer, code=code, status=status,
                  error="gh: x\n", ref=ref,
                  objects={"c" * 40: ("c" * 40 + " tree " + "d" * 40,
                                      "200 OK", 0, "")})
    during = (tmp_path / "out" / "temp").read_text(encoding="utf-8").split()
    assert len(during) == 1, during
    assert during[0].startswith("tag-check."), during
    assert list((tmp_path / "tmp").iterdir()) == []


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("framing", sorted(FRAMINGS))
@pytest.mark.parametrize("ok, unprocessable", [
    ("200 OK", UNPROCESSABLE), ("200", "422")])
def test_the_tag_check_reads_gh_s_answer_however_its_lines_end(
        job, framing, ok, unprocessable, tmp_path):
    """The check reads the same status, and finds the same answer after the
    headers, however the status line and headers end and whether or not
    the status line has a reason phrase. gh on the runner is not pinned,
    and a re-run of a release uses the tag's own copy of this check."""
    result, args = run_tag_check(job, tmp_path / "built", BUILT, code=ok,
                                 framing=framing)
    assert result.returncode == 0, result.stdout + result.stderr
    assert args == ("api --include repos/owner/htmail/commits/refs/tags/"
                    "v1.2.3 --jq .sha")
    result, _ = run_tag_check(job, tmp_path / "gone", GONE,
                              code=unprocessable, status=1, error="gh: x\n",
                              framing=framing,
                              ref=(NOT_FOUND, "404", 1, "gh: x\n"))
    assert result.returncode == 1
    assert "::error::v1.2.3 is gone from GitHub" in result.stdout


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("kind", ["tree", "blob"])
def test_the_tag_check_stops_a_run_whose_tag_names_no_commit(
        job, kind, tmp_path):
    """A tag that names a tree or a blob, such as git/git's junio-gpg-pub
    or torvalds/linux's v2.6.11-tree, got the same 422 No commit found as
    a missing tag on 2026-12-06, but its ref lookup answered 200. Such a
    tag is not gone, and making it again would fail: it is a tag that
    changed, so once second lookups of the commit and the ref answer as
    the first did, the run stops and the version is given up."""
    ref = (f"refs/tags/v1.2.3 {kind} " + "c" * 40, "200 OK", 0, "")
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n", ref=ref)
    assert result.returncode == 1
    assert args.splitlines() == FOUR_LOOKUPS
    assert result.stdout == (
        f"::error::v1.2.3 no longer names a commit on GitHub, but this run "
        f"built {BUILT}. The tag rulesets should keep a tag from moving: "
        "leave it as it is, find out how it changed, and release the next "
        "version.\n")


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("ref, said", [
    (('{"message":"Server Error"}', "502 Bad Gateway", 1,
      "gh: Server Error (HTTP 502)\n"), "gh: Server Error (HTTP 502)"),
    (('{"message":"x"}', "404 Not Found", 1, "gh: x (HTTP 404)\n"),
     "gh: x (HTTP 404)"),
    ((NOT_FOUND, "403 Forbidden", 1, "gh: Not Found (HTTP 403)\n"),
     "gh: Not Found (HTTP 403)"),
    # gh said it worked, so the 404 is only text in its answer.
    ((NOT_FOUND, "404 Not Found", 0, ""),
     f'the answer "{NOT_FOUND}" {NOT_THE_REF}'),
    # The ref lookup's error is escaped as the first lookup's is.
    (('{"message":"x"}', "502 Bad Gateway", 1, "gh: a\nb\r100%\n"),
     "gh: a%0Ab%0D100%25"),
    (("", None, 1, "gh: Not Found (HTTP 404)\n"),
     "gh: Not Found (HTTP 404)"),
    (("refs/tags/v1.2.30 tree " + "c" * 40, "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.30 tree {"c" * 40}" {NOT_THE_REF}'),
    (("", "200 OK", 0, ""), f'the answer "" {NOT_THE_REF}'),
    (("refs/tags/v1.2.3\n::notice::x%", "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.3%0A::notice::x%25" {NOT_THE_REF}'),
    # The ref without what it names, which a ref lookup must show, or what
    # it names without the ref.
    (("refs/tags/v1.2.3", "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.3" {NOT_THE_REF}'),
    (("tree " + "c" * 40, "200 OK", 0, ""),
     f'the answer "tree {"c" * 40}" {NOT_THE_REF}'),
    # A ref that names a commit contradicts the commit lookup's 422.
    (("refs/tags/v1.2.3 commit " + "c" * 40, "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.3 commit {"c" * 40}" {NOT_THE_REF}'),
    (("refs/tags/v1.2.3 tree " + "C" * 40, "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.3 tree {"C" * 40}" {NOT_THE_REF}'),
    (("refs/tags/v1.2.3 tree " + "c" * 39, "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.3 tree {"c" * 39}" {NOT_THE_REF}'),
    (("refs/tags/v1.2.3 tree " + "c" * 40 + "\n::notice::x", "200 OK", 0,
      ""),
     (f'the answer "refs/tags/v1.2.3 tree {"c" * 40}%0A::notice::x" '
      f"{NOT_THE_REF}")),
    (None, "stand-in gh: no answer for: " + REF_ARGS),
])
def test_a_failed_ref_lookup_is_a_failed_lookup(job, ref, said, tmp_path):
    """After the 422, only the ref lookup's own 404 Not Found, or the tag's
    exact ref with the type and SHA of the tag object, tree or blob it
    names, leads on to the second lookups that can say the tag is gone or
    names no commit. Anything else is a lookup to retry, escaped like gh's
    errors."""
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n", ref=ref)
    assert result.returncode == 1
    assert args.splitlines() == [COMMITS_ARGS, REF_ARGS]
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: {said}. Re-run the failed "
        "jobs once the lookup works.\n")


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("ref", [ABSENT, PRESENT])
@pytest.mark.parametrize("again", [
    # The tag came back, or was made, between the lookups.
    (BUILT, "200 OK", 0, ""),
    ("b" * 40, "200 OK", 0, ""),
    # GitHub or a proxy failed, or the repository could not be read.
    ('{"message":"Server Error"}', "502 Bad Gateway", 1,
     "gh: Server Error (HTTP 502)\n"),
    ABSENT,
    # GitHub's message under another status, or with gh saying it worked.
    (GONE, "404 Not Found", 1, "gh: x (HTTP 404)\n"),
    (GONE, UNPROCESSABLE, 0, ""),
    # Another message, or no answer at all.
    ('{"message":"No commit found for SHA: refs/tags/v1.2.30"}',
     UNPROCESSABLE, 1, "gh: x (HTTP 422)\n"),
    ("", None, 1, "gh: x\n"),
])
def test_the_tag_check_gives_up_a_version_only_if_github_answers_as_before(
        job, ref, again, tmp_path):
    """GitHub also answers 404 for a repository it will not show, and a tag
    can be made between two lookups. So once the ref lookup says the tag
    is gone or names no commit, the check looks the commit up again, and
    only the same 422 lets it go on to look the ref up again. Any other
    answer is a lookup to retry."""
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n", ref=ref,
                                 again=again)
    assert result.returncode == 1
    assert args.splitlines() == [COMMITS_ARGS, REF_ARGS, COMMITS_ARGS]
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: a second lookup of its commit "
        "did not answer as the first did. Re-run the failed jobs once the "
        "lookup works.\n")


SECOND_REF = "a second lookup of its ref did not answer as the first did"


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("ref, ref_again, said", [
    # A tag was made, or a tag that names no commit went, between the
    # lookups of the ref.
    (ABSENT, PRESENT, SECOND_REF),
    (PRESENT, ABSENT, SECOND_REF),
    # The tag kept its name but came to name something else between the
    # lookups of the ref.
    (PRESENT, ("refs/tags/v1.2.3 tree " + "d" * 40, "200 OK", 0, ""),
     SECOND_REF),
    (PRESENT, ("refs/tags/v1.2.3 tag " + "c" * 40, "200 OK", 0, ""),
     SECOND_REF),
    # GitHub or a proxy failed, or no answer came.
    (ABSENT, ('{"message":"Server Error"}', "502 Bad Gateway", 1,
              "gh: Server Error (HTTP 502)\n"), "gh: Server Error (HTTP 502)"),
    (PRESENT, ("", None, 1, "gh: a\nb\n"), "gh: a%0Ab"),
    # gh said it worked, but the answer is not the tag's ref.
    (ABSENT, (NOT_FOUND, "404 Not Found", 0, ""),
     f'the answer "{NOT_FOUND}" {NOT_THE_REF}'),
    (PRESENT, ("refs/tags/v1.2.30 tree " + "c" * 40, "200 OK", 0, ""),
     f'the answer "refs/tags/v1.2.30 tree {"c" * 40}" {NOT_THE_REF}'),
])
def test_the_tag_check_gives_up_a_version_only_if_its_ref_answers_as_before(
        job, ref, ref_again, said, tmp_path):
    """A tag can be made, or a tag that names no commit can go or come to
    name something else, after the ref lookup, and the commit lookup's 422
    would not show it. So the check looks the ref up once more, and only
    the answer it gave the first time, down to the SHA of what the tag
    names, lets the check say the tag is gone or names no commit. Any
    other answer is a lookup to retry."""
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n", ref=ref,
                                 ref_again=ref_again)
    assert result.returncode == 1
    assert args.splitlines() == FOUR_LOOKUPS
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: {said}. Re-run the failed "
        "jobs once the lookup works.\n")


# A tag object's SHA, then the type and SHA of what it names, as
# OBJECT_JQ prints them for git/tags/<sha>.
OBJECT_JQ = '.sha + " " + .object.type + " " + .object.sha'
SHAS = [str(digit) * 40 for digit in range(10)]
NO_LONGER = (
    f"::error::v1.2.3 no longer names a commit on GitHub, but this run "
    f"built {BUILT}. The tag rulesets should keep a tag from moving: "
    "leave it as it is, find out how it changed, and release the next "
    "version.\n")


def tagged(sha):
    """The tag's ref, naming the tag object sha."""
    return (f"refs/tags/v1.2.3 tag {sha}", "200 OK", 0, "")


def names(sha, kind, target):
    """The answer to a lookup of tag object sha that names target."""
    return (f"{sha} {kind} {target}", "200 OK", 0, "")


def object_args(sha):
    return f"api --include repos/owner/htmail/git/tags/{sha} --jq {OBJECT_JQ}"


def chain(depth, kind):
    """depth tag objects, SHAS[0] to SHAS[depth - 1], each naming the
    next, the last naming a kind at SHAS[9]."""
    return {SHAS[i]: names(SHAS[i], "tag" if i < depth - 1 else kind,
                           SHAS[i + 1] if i < depth - 1 else SHAS[9])
            for i in range(depth)}


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("depth", [1, 2, 5])
@pytest.mark.parametrize("kind", ["tree", "blob"])
def test_the_tag_check_gives_up_a_version_for_a_tag_object_of_no_commit(
        job, depth, kind, tmp_path):
    """Step 7 makes an annotated tag, so a release tag's ref names a tag
    object, not its commit. Once the ref answers as it did the first
    time, the check looks that tag object up, and any tag object it
    names, up to five: only a tree or a blob at the end means the tag
    names no commit."""
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n",
                                 ref=tagged(SHAS[0]),
                                 objects=chain(depth, kind))
    assert result.returncode == 1
    assert args.splitlines() == FOUR_LOOKUPS + [
        object_args(SHAS[i]) for i in range(depth)]
    assert result.stdout == NO_LONGER


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("depth", [1, 2, 5])
@pytest.mark.parametrize("target", [SHAS[9], BUILT])
def test_a_tag_object_that_names_a_commit_is_a_failed_lookup(
        job, depth, target, tmp_path):
    """A tag object that names a commit, as every tag step 7 makes does,
    contradicts the commit lookups' 422. Neither answer can be trusted,
    so the run stops as a lookup to retry, and the version stays."""
    objects = chain(depth, "commit")
    last = SHAS[depth - 1]
    objects[last] = names(last, "commit", target)
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n",
                                 ref=tagged(SHAS[0]), objects=objects)
    assert result.returncode == 1
    assert args.splitlines() == FOUR_LOOKUPS + [
        object_args(SHAS[i]) for i in range(depth)]
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: it names commit {target} "
        "through a tag object, but its commit lookups found no commit. "
        "Re-run the failed jobs once the lookup works.\n")


NOT_THE_OBJECT = (f"is not tag object {SHAS[0]} with the type and SHA of "
                  "what it names")


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("reply, said", [
    (('{"message":"Server Error"}', "502 Bad Gateway", 1,
      "gh: Server Error (HTTP 502)\n"), "gh: Server Error (HTTP 502)"),
    # A tag object the ref names is there, so its 404 is a failed lookup.
    ((NOT_FOUND, "404 Not Found", 1, "gh: Not Found (HTTP 404)\n"),
     "gh: Not Found (HTTP 404)"),
    (('{"message":"x"}', "502 Bad Gateway", 1, "gh: a\nb\r100%\n"),
     "gh: a%0Ab%0D100%25"),
    (("", None, 1, "gh: x\n"), "gh: x"),
    # gh said it worked, but the answer is not that object and what it
    # names.
    (names(SHAS[1], "tree", SHAS[9]),
     f'the answer "{SHAS[1]} tree {SHAS[9]}" {NOT_THE_OBJECT}'),
    (names(SHAS[0], "tree", "C" * 40),
     f'the answer "{SHAS[0]} tree {"C" * 40}" {NOT_THE_OBJECT}'),
    (names(SHAS[0], "tree", "c" * 39),
     f'the answer "{SHAS[0]} tree {"c" * 39}" {NOT_THE_OBJECT}'),
    (names(SHAS[0], "tag", SHAS[9] + "\n::notice::x%"),
     (f'the answer "{SHAS[0]} tag {SHAS[9]}%0A::notice::x%25" '
      f"{NOT_THE_OBJECT}")),
    (names(SHAS[0], "thing", SHAS[9]),
     f'the answer "{SHAS[0]} thing {SHAS[9]}" {NOT_THE_OBJECT}'),
    ((f"tree {SHAS[9]}", "200 OK", 0, ""),
     f'the answer "tree {SHAS[9]}" {NOT_THE_OBJECT}'),
    ((SHAS[0], "200 OK", 0, ""), f'the answer "{SHAS[0]}" {NOT_THE_OBJECT}'),
    (None, "stand-in gh: no answer for: " + object_args(SHAS[0])),
])
def test_a_failed_tag_object_lookup_is_a_failed_lookup(
        job, reply, said, tmp_path):
    """Only the tag object's own SHA, then the type and SHA of the
    commit, tag object, tree or blob it names, counts. Anything else is a
    lookup to retry, escaped like gh's errors."""
    result, args = run_tag_check(
        job, tmp_path, GONE, code=UNPROCESSABLE, status=1, error="gh: x\n",
        ref=tagged(SHAS[0]),
        objects={} if reply is None else {SHAS[0]: reply})
    assert result.returncode == 1
    assert args.splitlines() == FOUR_LOOKUPS + [object_args(SHAS[0])]
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: {said}. Re-run the failed "
        "jobs once the lookup works.\n")


@pytest.mark.parametrize("job", ["pypi", "github-release"])
@pytest.mark.parametrize("objects", [
    chain(6, "tree"),
    # A tag object that names itself, which git cannot make.
    {SHAS[0]: names(SHAS[0], "tag", SHAS[0])},
])
def test_the_tag_check_follows_at_most_five_tag_objects(
        job, objects, tmp_path):
    """No tag object step 7 makes names another, so after five the check
    stops as a lookup to retry, whatever GitHub answers."""
    result, args = run_tag_check(job, tmp_path, GONE, code=UNPROCESSABLE,
                                 status=1, error="gh: x\n",
                                 ref=tagged(SHAS[0]), objects=objects)
    assert result.returncode == 1
    assert len(args.splitlines()) == len(FOUR_LOOKUPS) + 5
    assert result.stdout == (
        "::error::Could not look up v1.2.3 on GitHub, so this run cannot "
        f"tell whether it still names {BUILT}: it names more than 5 tag "
        "objects, each naming the next. Re-run the failed jobs once the "
        "lookup works.\n")
