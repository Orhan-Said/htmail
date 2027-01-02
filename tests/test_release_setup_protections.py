"""setup_check.py on what guards a release besides the workflow's own
checks: the approval the pypi job waits for, and the protections GitHub
leaves off until someone turns them on."""
import pytest

from tests.github_answers import REPO, rc
from tests.test_release_docs import EACH_RELEASE, prose, step
from tests.test_release_setup_check import (
    REFS_RULE,
    REVIEW_RULE,
    problems,
    ready,
    sc,
)

NO_REVIEWER = ("environment pypi requires no reviewer, so a release uploads "
               "to PyPI without your approval; setup step 5 adds one")
# What GitHub says when it is asked to list alerts that are off, as it
# answered for this repository on 2027-01-02.
SECRETS_OFF = "gh: Secret scanning is disabled on this repository. (HTTP 404)"
DEPENDABOT_OFF = ("gh: Dependabot alerts are disabled for this repository. "
                  "(HTTP 403)")


def pypi(*rules, **changes):
    """GitHub's answer for the pypi environment, with these rules."""
    return ready(**{"environments/pypi": {
        "name": "pypi", "protection_rules": list(rules),
        "deployment_branch_policy": {"protected_branches": False,
                                     "custom_branch_policies": True},
        **changes}})


def refusing(path, said):
    """A ready repository's answers, but GitHub refuses path and says why."""
    fetch = ready()

    def answer(asked):
        if asked == f"repos/{REPO}/{path}":
            raise rc.ReleaseCheckError(f"gh api {asked}: {said}")
        return fetch(asked)
    return answer


@pytest.mark.parametrize("rules", [
    [], [REFS_RULE], [REFS_RULE, {**REVIEW_RULE, "reviewers": []}]],
    ids=["no-rules", "refs-only", "nobody-named"])
def test_a_pypi_environment_nobody_has_to_approve_is_reported(rules):
    """The pypi job then starts by itself once the smoke test passes, so a
    tag alone puts a release on PyPI."""
    assert problems(pypi(*rules)) == [NO_REVIEWER]


@pytest.mark.parametrize("answer, missing", [
    (pypi(protection_rules=None),
     "GitHub's answer for environment pypi has no protection_rules"),
    (pypi({"id": 2}), "GitHub's answer for environment pypi has no type"),
    (pypi({**REVIEW_RULE, "reviewers": None}),
     "GitHub's answer for environment pypi has no reviewers"),
    (pypi({**REVIEW_RULE, "reviewers": [{"reviewer": None}]}),
     "GitHub's answer for a reviewer of environment pypi has no reviewer"),
], ids=["rules", "type", "reviewers", "reviewer"])
def test_an_approval_it_cannot_read_is_reported_not_a_crash(answer, missing):
    assert problems(answer) == [f"approval of uploads to PyPI: {missing}"]


@pytest.mark.parametrize("path, what", [
    ("private-vulnerability-reporting", "private vulnerability reporting"),
    ("immutable-releases", "release immutability")])
def test_a_protection_that_is_off_is_reported(path, what):
    assert problems(ready(**{path: {"enabled": False}})) == [f"{what} is off"]
    assert problems(ready(**{path: {"enabled": None}})) == [
        f"{what}: GitHub's answer for {what} has no enabled"]
    # GitHub documents a 404 for release immutability that is off.
    assert problems(ready(**{path: None})) == [
        f"{what}: gh api repos/{REPO}/{path}: Not Found (HTTP 404)"]


@pytest.mark.parametrize("path, what, said", [
    ("secret-scanning/alerts?per_page=1", "secret scanning", SECRETS_OFF),
    ("dependabot/alerts?per_page=1", "Dependabot alerts", DEPENDABOT_OFF)])
def test_alerts_github_will_not_list_are_reported_with_its_reason(
        path, what, said):
    assert problems(refusing(path, said)) == [
        f"{what}: gh api repos/{REPO}/{path}: {said}"]
    assert problems(ready(**{path: {"message": "busy"}})) == [
        f"{what}: GitHub's answer for {what} is not a list"]


@pytest.mark.parametrize("path", ["secret-scanning/alerts?per_page=1",
                                  "dependabot/alerts?per_page=1"])
def test_an_open_alert_is_not_a_setup_problem(path):
    """The check asks whether the alerts are on. What one says is for the
    maintainer to weigh."""
    assert problems(ready(**{path: [{"number": 1, "state": "open"}]})) == []


def test_the_guide_turns_on_each_protection_the_check_asks_for():
    """Setup step 3 names each one, and step 8 says the check asks for it."""
    for what in [*sc.SWITCHES, *sc.ALERTS]:
        for number in (3, 8):
            assert what.lower() in prose(step(number)).lower(), (what, number)


def test_each_release_says_the_upload_waits_for_an_approval():
    assert ("Once the build and the smoke test pass, the `pypi` job waits for "
            "you, and nothing is on PyPI until you approve it. Open the run "
            "in the *Actions* tab, check that it is for the tag you made and "
            "the commit you wrote down, then choose *Review deployments*, "
            "`pypi` and *Approve and deploy*. If a run you did not start asks "
            "for approval, reject it, and find out who made its tag before "
            "you release anything.") in prose(EACH_RELEASE)
