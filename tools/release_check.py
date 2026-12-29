"""Checks release.yml runs before it uploads anything.

    python tools/release_check.py check --tag v0.1.0 --dist dist \\
        --changelog CHANGELOG.md --notes notes.md
    python tools/release_check.py stamp-dev --run 42 [--config htmail/config.py]
    python tools/release_check.py checks --repo OWNER/NAME --sha SHA \\
        --ruleset .github/rulesets/protect-main.json

check refuses the release unless dist/ holds exactly one wheel and one sdist
of the same version, the tag is v plus that version, and CHANGELOG.md has a
dated section for it. That section becomes the GitHub release notes.

stamp-dev turns VERSION = "0.1.0" into "0.1.0.dev42" for a TestPyPI
rehearsal, because TestPyPI, like PyPI, refuses a second upload of one
version.

checks refuses the release unless the latest run tests.yml made when the
tagged commit was pushed to main finished with success, and every check the
main ruleset requires passed in that run's latest attempt. A pull request's
checks ran on the pull request's own commits, and an admin can push to main
past the ruleset, so a commit on main has not necessarily passed them. Only
a job of that attempt counts: another workflow can name a job lint too, and
an earlier attempt's result is stale.

Standard library only, so the release job needs nothing installed to run it.
The GitHub questions go through gh, which every GitHub-hosted runner has.
"""
import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

# The GitHub App that runs GitHub Actions jobs.
ACTIONS_APP = 15368
_DATE_TAIL = re.compile(r" - \d{4}-\d{2}-\d{2}\s*")
_NEXT_SECTION = re.compile(r"^## ", re.MULTILINE)
_LINK_REFERENCE = re.compile(r"^\[[^\]]+\]:\s*\S")
_PLAIN_VERSION_LINE = re.compile(r'^VERSION = "(\d+\.\d+\.\d+)"$', re.MULTILINE)
_ANY_VERSION_LINE = re.compile(r'^VERSION = "([^"]*)"$', re.MULTILINE)
_METADATA_VERSION = re.compile(r"^Version: *(\S+) *$", re.MULTILINE)


class ReleaseCheckError(Exception):
    """A reason not to release, worded for the person reading the CI log."""


def _wheel_version(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as archive:
        metadata = [name for name in archive.namelist()
                    if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)]
        if len(metadata) != 1:
            raise ReleaseCheckError(f"{wheel.name} has no single METADATA")
        text = archive.read(metadata[0]).decode("utf-8")
    # Only the header block: the long description below it is free text.
    headers = text.split("\n\n", 1)[0]
    found = _METADATA_VERSION.search(headers)
    if not found:
        raise ReleaseCheckError(f"{wheel.name} METADATA names no Version")
    return found.group(1)


def built_version(dist: Path) -> str:
    """The version in dist/, which must hold this one build and nothing else.

    The uploads send every file dist/* matches, so an old wheel left there
    would go up next to the new one. Dot-files are not matched by that glob
    (uv build writes a .gitignore there), so they are left out here too.
    """
    entries = sorted(path.name for path in dist.iterdir()
                     if not path.name.startswith("."))
    wheels = [name for name in entries if name.endswith(".whl")]
    sdists = [name for name in entries if name.endswith(".tar.gz")]
    if len(wheels) != 1:
        raise ReleaseCheckError(
            f"expected one wheel in {dist}, found {len(wheels)}: {wheels}")
    if len(sdists) != 1:
        raise ReleaseCheckError(
            f"expected one sdist in {dist}, found {len(sdists)}: {sdists}")
    others = [name for name in entries if name not in wheels + sdists]
    if others:
        raise ReleaseCheckError(f"unexpected files in {dist}: {others}")
    version = _wheel_version(dist / wheels[0])
    if not wheels[0].startswith(f"htmail-{version}-"):
        raise ReleaseCheckError(
            f"wheel {wheels[0]} does not match its METADATA version {version}")
    if sdists[0] != f"htmail-{version}.tar.gz":
        raise ReleaseCheckError(
            f"sdist {sdists[0]} does not match the wheel's version {version}")
    return version


def check_tag(tag: str, version: str) -> None:
    if tag != f"v{version}":
        raise ReleaseCheckError(
            f"tag {tag} does not match version {version}; "
            f"expected tag v{version}")


def changelog_notes(text: str, version: str) -> str:
    """The body of the changelog's section for this version."""
    heading = re.compile(r"^## \[" + re.escape(version) + r"\](.*)$",
                         re.MULTILINE)
    found = heading.search(text)
    if not found:
        raise ReleaseCheckError(f"the changelog has no section for {version}")
    if not _DATE_TAIL.fullmatch(found.group(1)):
        raise ReleaseCheckError(
            f"{version} has no release date; write ## [{version}] - YYYY-MM-DD")
    body = text[found.end():]
    following = _NEXT_SECTION.search(body)
    if following:
        body = body[:following.start()]
    kept = [line for line in body.splitlines()
            if not _LINK_REFERENCE.match(line)]
    notes = "\n".join(kept).strip()
    if not notes:
        raise ReleaseCheckError(f"the section for {version} is empty")
    return notes


def stamp_dev(config_text: str, run_number: int) -> str:
    """config.py with its X.Y.Z version turned into X.Y.Z.devN."""
    if run_number < 1:
        raise ReleaseCheckError(f"run number must be positive: {run_number}")
    stamped, count = _PLAIN_VERSION_LINE.subn(
        lambda found: f'VERSION = "{found.group(1)}.dev{run_number}"',
        config_text)
    if count != 1:
        raise ReleaseCheckError(
            'expected exactly one line VERSION = "X.Y.Z" in the config, '
            f"found {count}")
    return stamped


def gh_api(path: str) -> object:
    """The JSON GitHub answers for a GET of path, through gh's own login:
    GH_TOKEN in a workflow, the owner's gh auth on a laptop. It names
    github.com, as gh sends a call that names no host to GH_HOST, or to
    the only host its config has a login for."""
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "--method", "GET", path],
        capture_output=True, text=True, check=False)
    if result.returncode != 0:
        said = (result.stderr or result.stdout).strip()
        raise ReleaseCheckError(f"gh api {path}: {said}")
    # json raises RecursionError for an answer nested too deep.
    try:
        return json.loads(result.stdout)
    except (ValueError, RecursionError) as exc:
        raise ReleaseCheckError(
            f"gh api {path}: GitHub's answer is not JSON it can read: "
            f"{exc}") from None


def _field(answer, key: str, kind: type, what: str):
    """answer[key], refused unless GitHub sent it as a kind. A missing or
    null field would otherwise crash the check with a traceback, or compare
    as something it is not."""
    value = answer.get(key) if isinstance(answer, dict) else None
    if not isinstance(value, kind) or (
            isinstance(value, bool) and kind is not bool):
        raise ReleaseCheckError(f"GitHub's answer for {what} has no {key}")
    return value


def _shaped(answer, kind: type, what: str):
    """answer, refused unless it is a kind: a dict or a list."""
    if not isinstance(answer, kind):
        shape = "an object" if kind is dict else "a list"
        raise ReleaseCheckError(f"GitHub's answer for {what} is not {shape}")
    return answer


def ruleset_file(path: Path) -> object:
    """The JSON the ruleset file at path holds. A file that is not UTF-8
    JSON is refused, not a crash: the commands that read one catch only
    ReleaseCheckError and OSError. json raises RecursionError for one
    nested too deep."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ReleaseCheckError(f"{path} is not UTF-8 JSON: {exc}") from None


def required_checks(ruleset) -> list[tuple[str, int]]:
    """Each check the ruleset requires, with the GitHub App that must run it.
    The ruleset is a file's JSON, so any other shape is refused, not a
    crash: the commands that call this catch only ReleaseCheckError."""
    rules = ruleset.get("rules") if isinstance(ruleset, dict) else None
    if not isinstance(rules, list) or not all(
            isinstance(rule, dict) and isinstance(rule.get("type"), str)
            for rule in rules):
        raise ReleaseCheckError("the ruleset has no list of typed rules")
    found = [rule for rule in rules if rule["type"] == "required_status_checks"]
    if len(found) != 1:
        raise ReleaseCheckError("the ruleset has no required checks rule")
    parameters = found[0].get("parameters")
    checks = (parameters.get("required_status_checks")
              if isinstance(parameters, dict) else None)
    if not isinstance(checks, list):
        raise ReleaseCheckError("the required checks rule of the ruleset has "
                                "no list of checks")
    if not checks:
        raise ReleaseCheckError("the ruleset requires no checks")
    required = []
    for check in checks:
        context = check.get("context") if isinstance(check, dict) else None
        if not isinstance(context, str) or not context:
            raise ReleaseCheckError("a check the ruleset requires has no name")
        if not _is_id(check.get("integration_id")):
            raise ReleaseCheckError(f"{context} names no app")
        required.append((context, check["integration_id"]))
    return required


def _is_id(value) -> bool:
    """Whether value is a GitHub ID: an int, and not a bool, which Python
    counts as one."""
    return isinstance(value, int) and not isinstance(value, bool)


def _last(runs: list[dict], key: str, read, which: str) -> dict:
    """The run in runs whose key, as read reads it, comes last. GitHub
    documents its IDs as unique, not as increasing, so the order comes from
    key. Two runs with the same value cannot be put in order and are
    refused."""
    ordered = sorted(runs, key=read)
    if len(ordered) > 1 and read(ordered[-1]) == read(ordered[-2]):
        raise ReleaseCheckError(
            f"two {which} have the same {key}, {ordered[-1][key]}")
    return ordered[-1]


def unpassed_checks(required, run: dict, jobs: list[dict]) -> list[str]:
    """Why each required check has not passed in the latest attempt of run,
    whose jobs are jobs: no job of its name, or one that has not finished
    or ended other than success. An attempt lists each of its jobs once,
    those Re-run failed jobs copied from the attempt before it included.
    Only GitHub Actions runs jobs, so a check another app must run cannot
    be judged here and is refused. A job of another run or attempt, two
    jobs of one name, and a job GitHub sent without what this reads are
    refused too: any of them could be the job a required check counts."""
    run_id = _field(run, "id", int, "the tests.yml run")
    attempt = _field(run, "run_attempt", int, "the tests.yml run")
    what = "a job"
    for job in jobs:
        _field(_shaped(job, dict, what), "name", str, what)
        ident = _field(job, "id", int, what)
        of = (_field(job, "run_id", int, what),
              _field(job, "run_attempt", int, what))
        if of != (run_id, attempt):
            raise ReleaseCheckError(
                f"job {ident} is of run {of[0]} attempt {of[1]}, "
                f"not run {run_id} attempt {attempt}")
    problems = []
    for name, app in required:
        if not _is_id(app):
            raise ReleaseCheckError(f"{name} names no app")
        if app != ACTIONS_APP:
            raise ReleaseCheckError(
                f"{name} must come from GitHub Actions, app {ACTIONS_APP}, "
                f"not app {app}; this check reads only Actions jobs")
        mine = [job for job in jobs if job["name"] == name]
        if len(mine) > 1:
            raise ReleaseCheckError(
                f"tests.yml run {run_id} attempt {attempt} has {len(mine)} "
                f"jobs named {name}")
        if not mine:
            problems.append(f"{name}: no job")
            continue
        status = _field(mine[0], "status", str, f"job {name}")
        conclusion = _conclusion(mine[0], f"job {name}")
        if status != "completed":
            problems.append(f"{name}: {status}")
        elif conclusion != "success":
            problems.append(f"{name}: {conclusion}")
    return problems


def _is_push_to_main(run, sha: str) -> bool:
    """Whether run is a push of sha to main. A run GitHub sent without the
    event, branch or commit this reads is refused rather than skipped: it
    may be the latest push run, and skipping it would let an older one
    decide. A run made by a tag's push names the tag as its branch, and a
    null branch names none, so neither is main."""
    what = "a tests.yml run"
    event = _field(_shaped(run, dict, what), "event", str, what)
    head_sha = _field(run, "head_sha", str, what)
    branch = run.get("head_branch", ...)
    if not (branch is None or isinstance(branch, str)):
        raise ReleaseCheckError(f"GitHub's answer for {what} has no "
                                "head_branch")
    return event == "push" and branch == "main" and head_sha == sha


# The most items of one list this check reads: 10 pages. GitHub lists at
# most 1000 results of a filtered query such as tests.yml's runs for a
# commit, and an attempt of tests.yml has far fewer jobs.
MOST_LISTED = 1000
PAGE_SIZE = 100


def _every_page(fetch, path: str, key: str, what: str, item: str) -> list:
    """Every item of the list GitHub pages at path, PAGE_SIZE a page. Each
    page must give the first page's total_count, and the items read must
    come to it: a count that changed means the list changed while it was
    read, and one that does not match the items means the answer is not
    what it seems. Only the last page may be short. A count above
    MOST_LISTED is refused before more pages are read, so at most 10 are.
    An item listed twice means the list shifted between pages without
    changing its count, so another item went unread. When more than one
    page was read, the first is read again, and must list the same IDs, so
    that no item added at the front, with another gone, shifted one onto a
    later page. Its items as read then stand in: a run may have moved on."""
    joiner = "&" if "?" in path else "?"
    items = []
    total = None
    page = 0
    while total is None or len(items) < total:
        page += 1
        answer = fetch(f"{path}{joiner}per_page={PAGE_SIZE}&page={page}")
        found = _field(answer, key, list, what)
        count = _field(answer, "total_count", int, what)
        if total is None and count > MOST_LISTED:
            raise ReleaseCheckError(
                f"GitHub's answer for {what} counts {count}, more than the "
                f"{MOST_LISTED} this check reads")
        if total is not None and count != total:
            raise ReleaseCheckError(
                f"GitHub's answer for {what} changed its count from "
                f"{total} to {count} while it was read")
        total = count
        items.extend(found)
        if len(found) < PAGE_SIZE and len(items) < total:
            break
    if len(items) != total:
        raise ReleaseCheckError(
            f"GitHub's answer for {what} counts {total} but lists "
            f"{len(items)}")
    seen = set()
    ids = []
    for listed in items:
        ident = _field(_shaped(listed, dict, item), "id", int, item)
        if ident in seen:
            raise ReleaseCheckError(
                f"GitHub's answer for {what} lists ID {ident} twice")
        seen.add(ident)
        ids.append(ident)
    if page > 1:
        again = fetch(f"{path}{joiner}per_page={PAGE_SIZE}&page=1")
        reread = _field(again, key, list, what)
        first = [_field(_shaped(listed, dict, item), "id", int, item)
                 for listed in reread]
        if (_field(again, "total_count", int, what) != total
                or first != ids[:PAGE_SIZE]):
            raise ReleaseCheckError(f"GitHub's answer for {what} changed while "
                                    "it was read: its first page, read again, "
                                    "is not what it was")
        return [*reread, *items[PAGE_SIZE:]]
    return items


def tests_run(repo: str, sha: str, fetch) -> dict:
    """The latest run tests.yml made when sha was pushed to main, refused
    unless its latest attempt finished with success. A commit pushed to
    main twice has a run for each push, and only the latest says how the
    commit stands now: an older pass is stale. The latest is the one with
    the highest run number, which GitHub documents as going up with each
    run of a workflow. A re-run keeps its run's ID and number and starts a
    new attempt, which the run then names, so an unfinished re-run is
    refused too. The query asks GitHub for only these runs; each is checked
    here again, so a filter GitHub ignored cannot let another run count. A
    run is tests.yml's when its workflow ID is: GitHub sends a run's path
    in more than one form, and a workflow file name may hold an @."""
    workflow = _field(fetch(f"repos/{repo}/actions/workflows/tests.yml"),
                      "id", int, "tests.yml")
    runs = _every_page(fetch, f"repos/{repo}/actions/workflows/tests.yml/runs"
                       f"?head_sha={sha}&event=push&branch=main",
                       "workflow_runs", "tests.yml runs", "a tests.yml run")
    what = "a tests.yml run"
    pushes = [run for run in runs if _is_push_to_main(run, sha)
              and _field(run, "workflow_id", int, what) == workflow]
    if not pushes:
        raise ReleaseCheckError(
            f"tests.yml has no push run on main for {sha}")
    latest = _last(pushes, "run_number",
                   lambda run: _field(run, "run_number", int, what),
                   f"tests.yml push runs on main for {sha}")
    _field(latest, "run_attempt", int, what)
    status = _field(latest, "status", str, what)
    which = f"the latest tests.yml push run on main for {sha}"
    if status != "completed":
        raise ReleaseCheckError(f"{which} is {status}, not completed")
    conclusion = _conclusion(latest, what)
    if conclusion != "success":
        raise ReleaseCheckError(f"{which} ended {conclusion}, not success")
    return latest


def attempt_jobs(repo: str, run: dict, fetch) -> list[dict]:
    """Every job of run's latest attempt. A run keeps one check suite
    across its attempts, and Re-run failed jobs gives the jobs it copies
    the start times they had in the attempt before, so nothing in the
    suite says which attempt a check run is of. The attempt's own jobs
    do."""
    run_id = _field(run, "id", int, "the tests.yml run")
    attempt = _field(run, "run_attempt", int, "the tests.yml run")
    return _every_page(fetch, f"repos/{repo}/actions/runs/{run_id}/attempts/"
                       f"{attempt}/jobs", "jobs",
                       f"tests.yml run {run_id} attempt {attempt}", "a job")


def _conclusion(answer: dict, what: str) -> str | None:
    """answer's conclusion, which GitHub sends as null until a run ends."""
    value = answer.get("conclusion", ...)
    if not (value is None or isinstance(value, str)):
        raise ReleaseCheckError(f"GitHub's answer for {what} has no "
                                "conclusion")
    return value


def unchanged_run(repo: str, run: dict, fetch,
                  workflow: str = "tests.yml") -> None:
    """Refuse unless run, of workflow, asked for again, is still the
    attempt whose jobs were read, with the status and conclusion it had. A
    re-run that started while they were read is a new attempt, which
    decides now, and those jobs say nothing of it. GitHub numbers a run's
    attempts up from 1. The answer must be run itself, and each field is
    compared as the type GitHub sends it. This covers a re-run that starts
    while the jobs are read, not one that starts after the runs are last
    read: a check that only reads cannot see that, and the jobs read
    decide."""
    what = f"the {workflow} run"
    run_id = _field(run, "id", int, what)
    now = _shaped(fetch(f"repos/{repo}/actions/runs/{run_id}"), dict, what)
    answered = _field(now, "id", int, what)
    if answered != run_id:
        raise ReleaseCheckError(
            f"GitHub's answer for {workflow} run {run_id} is run {answered}")

    def state(of: dict) -> tuple[int, str, str | None]:
        return (_field(of, "run_attempt", int, what),
                _field(of, "status", str, what), _conclusion(of, what))

    def said(of: dict) -> str:
        return "attempt {}, {}, {}".format(*state(of))

    if state(now) != state(run):
        raise ReleaseCheckError(
            f"{workflow} run {run_id} changed while its jobs were read: it "
            f"was {said(run)}, and is now {said(now)}")


def still_latest(repo: str, sha: str, run: dict, fetch) -> None:
    """Refuse unless tests_run, asked again once run's jobs were read,
    picks run again in the same attempt. A push of sha to main that
    started while they were read makes a newer run, which decides now, and
    the jobs read say nothing of it, even when it passed. Listing the runs
    again also catches one the first listing missed because the list
    changed while it was paged."""
    again = tests_run(repo, sha, fetch)

    def which(of: dict) -> tuple[int, ...]:
        return tuple(_field(of, key, int, "the tests.yml run")
                     for key in ("id", "run_number", "run_attempt"))

    if which(again) != which(run):
        def said(of: dict) -> str:
            return "run {}, number {}, attempt {}".format(*which(of))
        raise ReleaseCheckError(
            f"the latest tests.yml push run on main for {sha} changed while "
            f"its jobs were read: it was {said(run)}, and is now "
            f"{said(again)}")


RULESET_FIELDS = ("target", "enforcement", "conditions", "bypass_actors",
                  "rules")


# Rule parameters GitHub fills in when a ruleset file leaves them out, each
# at the value it gives them then, which weakens nothing. A parameter at
# that value is left out of the comparison, on both sides; at any other
# value it is a difference, so turning one on still shows. pull_request's
# came from the live protect main on 2026-12-01; the rest are GitHub's
# documented defaults. A file may also name one, so the PUT sets it.
GITHUB_DEFAULTS = {
    "pull_request": {
        "allowed_merge_methods": ["merge", "squash", "rebase"],
        "require_extra_approval_for_unattributed_changes": True,
        "required_reviewers": [],
    },
    "required_status_checks": {
        "do_not_enforce_on_create": False,
        "strict_required_status_checks_policy": False,
    },
    "update": {"update_allows_fetch_and_merge": False},
}


def matches(expected, actual) -> bool:
    """Whether actual is what expected says: a dict with the same keys, a
    list of the same length in any order, a value of the same type. A key
    the file does not name can be an option that weakens a rule, and one
    more bypass actor is a hole.

    It is an equivalence: same-type values compare with ==, dicts by their
    keys and the values under them, lists by pairing items. Two items that
    both match a third match each other, so each item of expected takes
    the first item of actual left that matches it, and no pairing is lost
    by not trying the others."""
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and expected.keys() == actual.keys()
                and all(matches(value, actual[key])
                        for key, value in expected.items()))
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(expected) != len(actual):
            return False
        left = actual
        for wanted in expected:
            index = next((index for index, item in enumerate(left)
                          if matches(wanted, item)), None)
            if index is None:
                return False
            left = left[:index] + left[index + 1:]
        return True
    return type(expected) is type(actual) and expected == actual


def without_defaults(rules):
    """rules with each parameter at its GITHUB_DEFAULTS value left out, and
    a rule left with no parameters given none."""
    def trimmed(rule):
        if not (isinstance(rule, dict)
                and isinstance(rule.get("parameters"), dict)):
            return rule
        rule_type = rule.get("type")
        # Only a name can look up the defaults; a list cannot be a key.
        defaults = (GITHUB_DEFAULTS.get(rule_type, {})
                    if isinstance(rule_type, str) else {})
        kept = {key: value for key, value in rule["parameters"].items()
                if not (key in defaults and matches(defaults[key], value))}
        rest = {key: value for key, value in rule.items()
                if key != "parameters"}
        return {**rest, "parameters": kept} if kept else rest

    return [trimmed(rule) for rule in rules] if isinstance(rules, list) else rules


def live_ruleset(repo: str, name: str, fetch) -> dict:
    """The live ruleset named name, refused unless exactly one is."""
    # This list has no total_count, so a full page may not be all of it.
    summaries = _shaped(fetch(f"repos/{repo}/rulesets?per_page=100"), list,
                        "rulesets")
    if len(summaries) >= 100:
        raise ReleaseCheckError("the repository has 100 or more rulesets "
                                "and this check reads only the first 100")
    named = [_field(summary, "id", int, "rulesets") for summary in summaries
             if _field(summary, "name", str, "rulesets") == name]
    if len(named) != 1:
        count = "no live ruleset is" if not named else (
            f"{len(named)} live rulesets are")
        raise ReleaseCheckError(f"{count} named '{name}'")
    live = _shaped(fetch(f"repos/{repo}/rulesets/{named[0]}"), dict,
                   "the live ruleset")
    what = f"ruleset {named[0]}"
    answered = _field(live, "id", int, what), _field(live, "name", str, what)
    if answered != (named[0], name):
        raise ReleaseCheckError("GitHub's answer for {} is ruleset {}, named "
                                "'{}'".format(what, *answered))
    return live


def ruleset_differences(expected: dict, live: dict) -> list[str]:
    """Each of RULESET_FIELDS that expected, a ruleset file, has and live
    differs in. GitHub's other top-level fields, such as id, source and
    when it changed, are not compared, so neither would be a setting it
    added at the top level later."""
    def comparable(field, value):
        return without_defaults(value) if field == "rules" else value

    # matches recurses once per level.
    try:
        return [field for field in RULESET_FIELDS if field in expected
                and not matches(comparable(field, expected[field]),
                                comparable(field, live.get(field)))]
    except RecursionError:
        raise ReleaseCheckError(
            "the rulesets are nested too deep to compare") from None


def _check(args: argparse.Namespace) -> None:
    version = built_version(Path(args.dist))
    check_tag(args.tag, version)
    notes = changelog_notes(
        Path(args.changelog).read_text(encoding="utf-8"), version)
    Path(args.notes).write_text(notes + "\n", encoding="utf-8")
    print(f"release check: htmail {version} ok")


def _stamp(args: argparse.Namespace) -> None:
    config = Path(args.config)
    stamped = stamp_dev(config.read_text(encoding="utf-8"), args.run)
    config.write_text(stamped, encoding="utf-8")
    print(_ANY_VERSION_LINE.search(stamped).group(1))


def _checks(args: argparse.Namespace) -> None:
    ruleset = ruleset_file(Path(args.ruleset))
    required = required_checks(ruleset)
    # gh_api is looked up here, at call time, so a test can stand in for it.
    run = tests_run(args.repo, args.sha, gh_api)
    jobs = attempt_jobs(args.repo, run, gh_api)
    unchanged_run(args.repo, run, gh_api)
    still_latest(args.repo, args.sha, run, gh_api)
    problems = unpassed_checks(required, run, jobs)
    if problems:
        raise ReleaseCheckError(
            f"the checks main requires have not all passed on {args.sha}: "
            + "; ".join(problems))
    print(f"release check: the {len(required)} checks main requires "
          f"passed on {args.sha}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release_check", description="Checks run before a release.")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser(
        "check", help="check the tag, the build and the changelog")
    check.add_argument("--tag", required=True)
    check.add_argument("--dist", required=True)
    check.add_argument("--changelog", required=True)
    check.add_argument("--notes", required=True,
                       help="where to write the release notes")
    check.set_defaults(handler=_check)

    stamp = commands.add_parser(
        "stamp-dev", help="add .devN to the version for a TestPyPI rehearsal")
    stamp.add_argument("--run", type=int, required=True)
    stamp.add_argument("--config", default="htmail/config.py")
    stamp.set_defaults(handler=_stamp)

    checks = commands.add_parser(
        "checks", help="check main's required checks passed on a commit")
    checks.add_argument("--repo", required=True, help="OWNER/NAME")
    checks.add_argument("--sha", required=True)
    checks.add_argument("--ruleset", required=True,
                        help="the ruleset file that names the checks")
    checks.set_defaults(handler=_checks)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        args.handler(args)
    except (ReleaseCheckError, OSError) as exc:
        print(f"release check: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
