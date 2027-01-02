"""Checks that the repository is set up for a release as docs/releasing.md
says, after the setup and again before every tag.

    python3.12 tools/setup_check.py --repo OWNER/NAME [--rulesets DIR]

It reports every way the repository differs from that setup: its
visibility and default branch, whether Actions and the release's workflows
are on, and Actions runs the actions they use, how long workflow artifacts
are kept, the self-hosted runners and their variables, the refs each
upload environment takes runs from, each live ruleset against its file in
.github/rulesets, the Windows check protect main requires, the approval an
upload to PyPI waits for, and whether private vulnerability reporting,
release immutability, secret scanning and Dependabot alerts are on. One
failed question does not hide the answers to the rest.

It only reads, through gh, and needs release_check.py next to it.
"""
import argparse
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
# python3.12 -P, or PYTHONSAFEPATH, leaves this script's own directory, where
# release_check.py is, off sys.path.
sys.path.insert(0, str(_HERE))
import release_check as rc

# The environment each upload job names, and the only refs it may run from.
ENVIRONMENTS = {"pypi": (("v*", "tag"),), "testpypi": (("main", "branch"),)}
RUNNER_VARIABLES = ("LINUX_RUNNER", "MACOS_RUNNER")
# The workflows a release runs: tests.yml on main for the tagged commit, and
# release.yml for the tag. A disabled one starts no run when pushed to.
WORKFLOWS = ("release.yml", "tests.yml")
# tests.yml skips this job while the repository is private, where billing
# blocks Windows runners. Setup step 4 makes it required once the
# repository is public; until then a release would not wait for it.
WINDOWS_CHECK = ("windows locking", rc.ACTIONS_APP)
# What the workflows' steps use besides the repository's own actions.
OWNED = "the GitHub-owned ones the workflows use"
RULESETS = _HERE.parent / ".github" / "rulesets"
# The ruleset files the setup imports. Each live ruleset is compared with
# its file, so one whose file is missing would go unchecked.
RULESET_FILES = ("protect-main.json", "release-tags-create.json",
                 "release-tags-freeze.json")
# What setup_problems compares a missing ruleset file's live ruleset with.
MISSING = rc.ReleaseCheckError(
    "there is no such file, so its live ruleset goes unchecked")
# A failed upload is re-run with the build's own files, and PyPI takes new
# files for a release for 14 days after its first upload. Those days start
# after the build made the files, so the files have to last a day longer.
MIN_RETENTION_DAYS = 15
# The protections GitHub answers {"enabled": true} for while they are on.
SWITCHES = {
    "private vulnerability reporting": "private-vulnerability-reporting",
    "release immutability": "immutable-releases"}
# The alerts GitHub lists while they are on. It refuses the list, and says
# why, while they are off. The check asks for one alert and reads none.
ALERTS = {"secret scanning": "secret-scanning/alerts?per_page=1",
          "Dependabot alerts": "dependabot/alerts?per_page=1"}


def _refs(pairs) -> str:
    return ", ".join(f"{name} ({kind})" for name, kind in sorted(pairs))


def _whole_list(page: dict, key: str, what: str) -> list:
    """page's list under key, refused when GitHub has more than one page:
    a setting on the second page would go unread."""
    items = rc._field(page, key, list, what)
    total = rc._field(page, "total_count", int, what)
    if total > len(items):
        raise rc.ReleaseCheckError(
            f"the repository has {total} {what} and this "
            f"check reads only the first {len(items)}")
    return items


def _repository_problems(repo: str, fetch) -> list[str]:
    found = fetch(f"repos/{repo}")
    visibility = rc._field(found, "visibility", str, "the repository")
    branch = rc._field(found, "default_branch", str, "the repository")
    return ([] if visibility == "public" else
            [f"the repository is {visibility}, not public"]) + (
        [] if branch == "main" else
        [f"the default branch is {branch}, not main"])


def _actions_problems(repo: str, fetch) -> list[str]:
    """With Actions off a pushed tag starts no run, so nothing is
    released. Each workflow step
    uses a GitHub-owned action, which GitHub runs only when it allows all
    actions, or selected ones with the GitHub-owned ones among them and
    none blocked: GitHub applies a pattern that starts with ! last, over
    the rest. The check matches no patterns, so it reports any such one."""
    answer = fetch(f"repos/{repo}/actions/permissions")
    if not rc._field(answer, "enabled", bool, "the Actions setting"):
        return ["GitHub Actions is off, so a pushed tag starts no workflow run"]
    allowed = rc._field(answer, "allowed_actions", str, "the Actions setting")
    if allowed == "all":
        return []
    if allowed == "local_only":
        return [f"GitHub Actions allows only local actions, not {OWNED}"]
    if allowed != "selected":
        return [(f"GitHub Actions allows {allowed} actions, a setting this "
                 "check does not know")]
    selected = fetch(f"repos/{repo}/actions/permissions/selected-actions")
    owned = rc._field(selected, "github_owned_allowed", bool,
                      "the selected actions")
    patterns = selected.get("patterns_allowed")
    patterns = [] if patterns is None else patterns
    if not (isinstance(patterns, list)
            and all(isinstance(pattern, str) for pattern in patterns)):
        raise rc.ReleaseCheckError("GitHub's answer for the selected actions "
                                   "has no list of patterns_allowed")
    return ([] if owned else [
        f"GitHub Actions allows selected actions, without {OWNED}"]) + [
        f"GitHub Actions blocks the actions that match {pattern.strip()}, "
        "and the setup blocks no actions"
        for pattern in patterns if pattern.strip().startswith("!")]


def _workflow_problems(repo: str, file: str, fetch) -> list[str]:
    state = rc._field(fetch(f"repos/{repo}/actions/workflows/{file}"),
                      "state", str, file)
    return [] if state == "active" else [
        f"workflow {file} is {state}, so a push starts no run of it"]


def _retention_problems(repo: str, fetch) -> list[str]:
    answer = fetch(f"repos/{repo}/actions/permissions/"
                   "artifact-and-log-retention")
    # An organization or enterprise policy can allow fewer days than the
    # repository asks for, and GitHub keeps the lower of the two.
    days = min(rc._field(answer, "days", int, "the retention setting"),
               rc._field(answer, "maximum_allowed_days", int,
                      "the retention setting"))
    if days >= MIN_RETENTION_DAYS:
        return []
    return [(f"workflow artifacts are kept for {days} days, fewer than the "
             f"{MIN_RETENTION_DAYS} a re-run of a failed upload can need")]


def _runner_problems(repo: str, fetch) -> list[str]:
    runners = _whole_list(fetch(f"repos/{repo}/actions/runners?per_page=100"),
                          "runners", "self-hosted runners")
    variables = _whole_list(
        fetch(f"repos/{repo}/actions/variables?per_page=30"),
        "variables", "variables")
    runner_names = [rc._field(runner, "name", str, "a self-hosted runner")
                    for runner in runners]
    variable_names = [rc._field(variable, "name", str, "a variable")
                      for variable in variables]
    return ([f"the self-hosted runner {runner} is still registered"
             for runner in runner_names]
            + [f"the variable {variable} still names a self-hosted runner"
               for variable in variable_names
               if variable in RUNNER_VARIABLES])


def _environment_problems(repo: str, name: str, wanted, fetch) -> list[str]:
    def takes(scope: str) -> list[str]:
        only = _refs(wanted)
        return [f"environment {name} takes runs from {scope}, not only {only}"]

    environment = rc._shaped(fetch(f"repos/{repo}/environments/{name}"), dict,
                          f"environment {name}")
    # null when the environment takes runs from any branch or tag.
    if environment.get("deployment_branch_policy") is None:
        return takes("any branch or tag")
    policy = rc._field(environment, "deployment_branch_policy", dict,
                    f"environment {name}")
    if policy.get("custom_branch_policies") is not True:
        return takes("protected branches")
    listed = _whole_list(fetch(f"repos/{repo}/environments/{name}/"
                               "deployment-branch-policies?per_page=100"),
                         "branch_policies", f"deployment rules for {name}")
    what = f"a deployment rule for {name}"

    def ref(rule) -> tuple[str, str]:
        rule_name = rc._field(rule, "name", str, what)
        # GitHub's older answers name no type for a branch rule.
        return rule_name, rc._field({"type": "branch", **rule}, "type", str, what)

    found = tuple(ref(rule) for rule in listed)
    return [] if sorted(found) == sorted(wanted) else takes(_refs(found))


def _ruleset_problems(repo: str, file: str, expected, fetch) -> list[str]:
    """How the ruleset file, whatever JSON it holds, and its live ruleset
    differ. The file's own faults come first and stay if the lookup fails."""
    if isinstance(expected, rc.ReleaseCheckError):
        return [f"ruleset {file}: {expected}"]
    if not isinstance(expected, dict):
        return [f"ruleset {file}: the file is not a JSON object"]
    fields = ("name", *rc.RULESET_FIELDS)
    unknown = ", ".join(sorted(set(expected) - set(fields)))
    name = expected.get("name")
    named = isinstance(name, str) and name != ""
    faults = [f"ruleset {file}: the file has {fault}" for fault in [
        *[f"no {field}" for field in fields if field not in expected],
        *(["a name that is empty or not a string"]
          if "name" in expected and not named else []),
        *([f"{unknown}, which the check does not compare"] if unknown else [])]]
    try:
        differ = rc.ruleset_differences(expected, rc.live_ruleset(
            repo, name, fetch)) if named else []
    except rc.ReleaseCheckError as exc:
        return [*faults, f"ruleset {file}: {exc}"]
    return [*faults, *[f"ruleset {file}: the live {field} differs from the "
                       "file" for field in differ]]


def _windows_problems(rulesets: dict[str, object]) -> list[str]:
    """Each live ruleset is checked against its file, so the file decides.
    A file that is missing or could not be read is its own problem."""
    if isinstance(rulesets.get("protect-main.json", MISSING),
                  rc.ReleaseCheckError):
        return []
    if WINDOWS_CHECK in rc.required_checks(rulesets["protect-main.json"]):
        return []
    return [(f"protect main does not require {WINDOWS_CHECK[0]}; setup step "
             "4 adds it")]


def _upload_approval_problems(repo: str, fetch) -> list[str]:
    """Without a reviewer the pypi job starts by itself once the smoke test
    passes, so a tag alone would put a release on PyPI."""
    what = "environment pypi"
    rules = rc._field(fetch(f"repos/{repo}/environments/pypi"),
                      "protection_rules", list, what)
    reviewers = [
        rc._field(each, "reviewer", dict, f"a reviewer of {what}")
        for rule in rules
        if rc._field(rule, "type", str, what) == "required_reviewers"
        for each in rc._field(rule, "reviewers", list, what)]
    return [] if reviewers else [
        (f"{what} requires no reviewer, so a release uploads to PyPI without "
         "your approval; setup step 5 adds one")]


def _switch_problems(repo: str, what: str, path: str, fetch) -> list[str]:
    enabled = rc._field(fetch(f"repos/{repo}/{path}"), "enabled", bool, what)
    return [] if enabled else [f"{what} is off"]


def _alert_problems(repo: str, what: str, path: str, fetch) -> list[str]:
    """An answer that is a list means the alerts are on. What is in it is for
    the maintainer to weigh, not a fault of the setup."""
    rc._shaped(fetch(f"repos/{repo}/{path}"), list, what)
    return []


def setup_problems(repo: str, rulesets: dict[str, object],
                   fetch) -> list[str]:
    """Every way the repository differs from the setup docs/releasing.md
    describes, with rulesets as _read reads each file. Each of
    RULESET_FILES is checked, whether or not rulesets has it. One failed
    question does not hide the answers to the rest."""
    checks = [
        ("repository", lambda: _repository_problems(repo, fetch)),
        ("actions", lambda: _actions_problems(repo, fetch)),
        *[(f"workflow {file}",
           lambda file=file: _workflow_problems(repo, file, fetch))
          for file in WORKFLOWS],
        ("artifact retention", lambda: _retention_problems(repo, fetch)),
        ("runners", lambda: _runner_problems(repo, fetch)),
        *[(f"environment {name}",
           lambda name=name, wanted=wanted: _environment_problems(
               repo, name, wanted, fetch))
          for name, wanted in ENVIRONMENTS.items()],
        *[(f"ruleset {file}",
           lambda file=file: _ruleset_problems(
               repo, file, rulesets.get(file, MISSING), fetch))
          for file in sorted({*RULESET_FILES, *rulesets})],
        ("windows locking", lambda: _windows_problems(rulesets)),
        ("approval of uploads to PyPI",
         lambda: _upload_approval_problems(repo, fetch)),
        *[(what, lambda what=what, path=path: _switch_problems(
            repo, what, path, fetch)) for what, path in SWITCHES.items()],
        *[(what, lambda what=what, path=path: _alert_problems(
            repo, what, path, fetch)) for what, path in ALERTS.items()],
    ]
    problems = []
    for label, check in checks:
        try:
            problems = [*problems, *check()]
        except rc.ReleaseCheckError as exc:
            problems = [*problems, f"{label}: {exc}"]
    return problems


def _read(path: Path) -> object:
    """The JSON the ruleset file at path holds or, for a file that cannot
    be read or is not UTF-8 JSON, the ReleaseCheckError that says so, which
    no JSON is. That is a problem setup_problems reports with the rest.
    json raises RecursionError for a file nested too deep."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        return rc.ReleaseCheckError(f"the file could not be read: {exc}")
    except (ValueError, RecursionError) as exc:
        return rc.ReleaseCheckError(f"the file is not UTF-8 JSON: {exc}")


def _setup(args: argparse.Namespace) -> None:
    rulesets = {path.name: _read(path)
                for path in sorted(Path(args.rulesets).glob("*.json"))}
    problems = setup_problems(args.repo, rulesets, rc.gh_api)
    if problems:
        raise rc.ReleaseCheckError(
            f"{args.repo} is not set up for a release:\n"
            + "\n".join(f"- {problem}" for problem in problems))
    print(f"release setup: {args.repo} is set up as docs/releasing.md says")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="setup_check",
        description="Checks the repository settings the release guide sets.")
    parser.add_argument("--repo", required=True, help="OWNER/NAME")
    parser.add_argument("--rulesets", default=str(RULESETS),
                        help="the folder of ruleset files to compare")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _setup(args)
    except (rc.ReleaseCheckError, OSError) as exc:
        print(f"release setup: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
