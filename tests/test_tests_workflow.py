"""Which runners tests.yml picks.

The self-hosted runners keep what a job leaves behind. Pushes, manual runs
and pull requests from branches of this repository use them when the
repository variables name them; a pull request from any other repository
runs on GitHub-hosted runners. A fork can still edit its own copy of this
file, so docs/releasing.md says what to do before the repository goes public.

The runs-on and if expressions are evaluated here, with GitHub's &&, || and
! read as Python's and, or and not, which treat their operands the same way.
"""
import re

import yaml

from tests.paths import REPO_ROOT

with open(REPO_ROOT / ".github" / "workflows" / "tests.yml",
          encoding="utf-8") as _handle:
    WORKFLOW = yaml.safe_load(_handle)
JOBS = WORKFLOW["jobs"]

REPOSITORY = "owner/htmail"
SELF_HOSTED = {"LINUX_RUNNER": "self-hosted-linux",
               "MACOS_RUNNER": "self-hosted-macos"}


class _Null:
    """GitHub's null: any property of it is null too, and it is falsy."""

    def __getattr__(self, name):
        return self

    def __bool__(self):
        return False

    def __eq__(self, other):
        return other is None or isinstance(other, _Null)

    __hash__ = None


NULL = _Null()


class _Context:
    def __init__(self, values):
        self._values = values

    def __getattr__(self, name):
        value = self._values.get(name)
        if value is None:
            return NULL
        return _Context(value) if isinstance(value, dict) else value


def evaluate(expression, contexts):
    inner = re.fullmatch(r"\$\{\{(.*)\}\}", expression.strip()).group(1)
    python = re.sub(r"!(?!=)", " not ",
                    inner.replace("&&", " and ").replace("||", " or "))
    names = {key: _Context(value) for key, value in contexts.items()}
    return eval(python, {"__builtins__": {}}, names)


def runner(job, event, os="ubuntu-latest", head_repo=REPOSITORY,
           variables=SELF_HOSTED):
    github = {"event_name": event, "repository": REPOSITORY, "event": {}}
    if event == "pull_request":
        repo = None if head_repo is None else {"full_name": head_repo}
        github["event"] = {"pull_request": {"head": {"repo": repo}}}
    return evaluate(JOBS[job]["runs-on"],
                    {"github": github, "vars": variables,
                     "matrix": {"os": os}})


def test_only_the_three_jobs_can_use_the_self_hosted_runners():
    assert {name for name, job in JOBS.items()
            if "vars." in job["runs-on"]} == {"test", "lint", "browser"}
    assert JOBS["test"]["strategy"]["matrix"]["os"] == ["ubuntu-latest",
                                                        "macos-latest"]


def test_this_repositorys_own_runs_use_the_self_hosted_runners():
    for event in ("push", "workflow_dispatch", "pull_request"):
        assert runner("test", event, os="ubuntu-latest") == "self-hosted-linux"
        assert runner("test", event, os="macos-latest") == "self-hosted-macos"
        assert runner("lint", event) == "self-hosted-linux"
        assert runner("browser", event) == "self-hosted-linux"


def test_pull_requests_from_other_repositories_use_github_hosted_runners():
    # None: the fork the pull request came from has since been deleted.
    for head_repo in ("someone/htmail", None):
        assert runner("test", "pull_request", os="ubuntu-latest",
                      head_repo=head_repo) == "ubuntu-latest"
        assert runner("test", "pull_request", os="macos-latest",
                      head_repo=head_repo) == "macos-latest"
        assert runner("lint", "pull_request",
                      head_repo=head_repo) == "ubuntu-latest"
        assert runner("browser", "pull_request",
                      head_repo=head_repo) == "ubuntu-latest"


def test_without_the_variables_every_job_uses_github_hosted_runners():
    for event in ("push", "pull_request"):
        assert runner("test", event, os="ubuntu-latest",
                      variables={}) == "ubuntu-latest"
        assert runner("test", event, os="macos-latest",
                      variables={}) == "macos-latest"
        assert runner("lint", event, variables={}) == "ubuntu-latest"
        assert runner("browser", event, variables={}) == "ubuntu-latest"


def test_every_job_gets_a_read_only_token():
    """No job writes to the repository, and a pull request's code runs in
    these jobs."""
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for name, job in JOBS.items():
        assert "permissions" not in job, name


def test_no_checkout_leaves_the_token_in_the_workspace():
    """checkout writes the token into .git/config unless told not to, and
    the self-hosted runners keep the workspace after the job ends."""
    checkouts = [step for job in JOBS.values() for step in job["steps"]
                 if step.get("uses", "").startswith("actions/checkout@")]
    assert len(checkouts) == len(JOBS)
    for step in checkouts:
        assert step["with"] == {"persist-credentials": False}


def runs(job, event, private):
    """Whether job's if lets it run for event in a repository that is
    private or not. A job with no if always runs."""
    condition = JOBS[job].get("if")
    if condition is None:
        return True
    github = {"event_name": event, "repository": REPOSITORY,
              "event": {"repository": {"private": private}}}
    return bool(evaluate(condition, {"github": github}))


def test_the_windows_job_waits_until_the_repository_is_public():
    """GitHub billing blocks Windows runners on this private repository, so
    the job could only fail. A public repository runs it for free."""
    for event in ("push", "pull_request", "workflow_dispatch"):
        assert not runs("windows", event, private=True), event
        assert runs("windows", event, private=False), event


def test_every_other_job_runs_whatever_the_visibility():
    assert [name for name, job in JOBS.items() if "if" in job] == ["windows"]
