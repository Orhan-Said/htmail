"""The release check tool and a stand-in for gh api, shared by the tests
of the release checks that ask GitHub."""
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from unittest import mock

from tests.paths import REPO_ROOT

_spec = importlib.util.spec_from_file_location(
    "release_check", REPO_ROOT / "tools" / "release_check.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)


def tool(name):
    """tools/<name>.py, importing the release_check above, so a stand-in
    for its gh_api reaches the tool. The directory the tool puts on
    sys.path comes off again."""
    spec = importlib.util.spec_from_file_location(
        name, REPO_ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict("sys.modules", {"release_check": rc}), \
            mock.patch.object(sys, "path", list(sys.path)):
        spec.loader.exec_module(module)
    return module

REPO = "owner/htmail"
# The GitHub Actions app, which runs every check main requires.
ACTIONS = 15368


def answers(table):
    """A fetch that answers each API path from table, the way gh api does."""
    def fetch(path):
        if path not in table:
            raise rc.ReleaseCheckError(f"gh api {path}: Not Found (HTTP 404)")
        return table[path]
    return fetch


# JSON nested deeper than any Python here decodes. json then raises
# RecursionError, worded by version: 3.14 measures the C stack, not a
# count, and decodes 100,000 levels.
TOO_DEEP = "[" * 1_000_000 + "]" * 1_000_000


def too_deep_said() -> str:
    """What json says of TOO_DEEP on this Python."""
    try:
        json.loads(TOO_DEEP)
    except RecursionError as exc:
        return str(exc)
    raise AssertionError("json decoded TOO_DEEP")


def nested(depth):
    """A list holding a list, depth times over."""
    value = []
    for _ in range(depth):
        value = [value]
    return value


SHA = "c" * 40
RUN = 7
ATTEMPT = 2
SUITE = 70
TESTS_YML = 434578463


def at(second):
    """A time the way GitHub sends one, second seconds into a run."""
    return (datetime(2026, 12, 2, 3, 0, tzinfo=UTC)
            + timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%SZ")


def job(job_id, name, conclusion="success", status="completed", run_id=RUN,
        attempt=ATTEMPT):
    """A job of tests.yml run RUN's attempt ATTEMPT unless run_id or
    attempt says otherwise."""
    return {"id": job_id, "run_id": run_id, "run_attempt": attempt,
            "name": name, "status": status, "conclusion": conclusion,
            "started_at": at(job_id)}


def workflow_run(run_id=RUN, event="push", branch="main", sha=SHA,
                 workflow=TESTS_YML, status="completed", conclusion="success",
                 path=".github/workflows/tests.yml", number=None,
                 attempt=ATTEMPT):
    """A workflow run, the run_id-th run of its workflow unless number
    says otherwise."""
    return {"id": run_id, "run_attempt": attempt, "check_suite_id": SUITE,
            "event": event, "head_branch": branch, "head_sha": sha,
            "workflow_id": workflow, "path": path, "status": status,
            "conclusion": conclusion,
            "run_number": run_id if number is None else number}


RUN_PATH = f"repos/{REPO}/actions/runs/{RUN}"


def jobs_page(run_id=RUN, attempt=ATTEMPT, number=1):
    return (f"repos/{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs"
            f"?per_page=100&page={number}")


TESTS_YML_PATH = f"repos/{REPO}/actions/workflows/tests.yml"
TESTS_YML_ANSWER = {"id": TESTS_YML, "path": ".github/workflows/tests.yml"}

# The tests.yml push runs on main for SHA, as tests_run lists them.
RUNS_PATH = (f"repos/{REPO}/actions/workflows/tests.yml/runs"
             f"?head_sha={SHA}&event=push&branch=main&per_page=100&page=1")
