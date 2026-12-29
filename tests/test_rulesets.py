"""The tag rulesets that docs/releasing.md has the owner import.

A pushed v* tag runs the copy of release.yml at the tagged commit, so the
checks inside the workflow hold only while no one else can make such a tag
and no one can move one. These files are what GitHub enforces once they are
imported under Settings, Rules, Rulesets.
"""
import json

import yaml

from tests.paths import REPO_ROOT

RULESETS = REPO_ROOT / ".github" / "rulesets"
ADMIN = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
RELEASE_TAGS = {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}}


def load(name):
    return json.loads((RULESETS / name).read_text(encoding="utf-8"))


def test_only_an_admin_can_create_a_release_tag():
    ruleset = load("release-tags-create.json")
    assert ruleset["name"] == "release tags: admins create"
    assert ruleset["target"] == "tag"
    assert ruleset["enforcement"] == "active"
    assert ruleset["conditions"] == RELEASE_TAGS
    assert ruleset["rules"] == [{"type": "creation"}]
    assert ruleset["bypass_actors"] == [ADMIN]


def test_no_one_can_move_or_delete_a_release_tag():
    """No bypass at all. A tag whose release failed stays, and the next
    version is released, so nothing ever needs to move or delete one. The
    setup check reports the live ruleset when it differs from this file."""
    ruleset = load("release-tags-freeze.json")
    assert ruleset["name"] == "release tags: never move"
    assert ruleset["target"] == "tag"
    assert ruleset["enforcement"] == "active"
    assert ruleset["conditions"] == RELEASE_TAGS
    # The update rule's one parameter is meant for branches, so the file
    # leaves it out. The setup check takes it from GitHub only at its
    # default, false.
    assert ruleset["rules"] == [{"type": "update"}, {"type": "deletion"}]
    assert ruleset["bypass_actors"] == []


def test_main_requires_every_test_job_but_windows():
    """The release refuses a commit unless these passed on it, so a test leg
    missing here is one a release never waits for. Windows is left out
    until the repository is public: GitHub billing blocks that job while it
    is private, so tests.yml skips it, and the release refuses a skipped
    check."""
    with open(REPO_ROOT / ".github" / "workflows" / "tests.yml",
              encoding="utf-8") as handle:
        jobs = yaml.safe_load(handle)["jobs"]
    matrix = jobs["test"]["strategy"]["matrix"]
    expected = [f"test ({os}, {python})" for os in matrix["os"]
                for python in matrix["python-version"]]
    expected += [jobs["browser"]["name"], jobs["lint"]["name"]]
    assert set(jobs) == {"test", "lint", "browser", "windows"}

    ruleset = load("protect-main.json")
    (rule,) = [rule for rule in ruleset["rules"]
               if rule["type"] == "required_status_checks"]
    checks = rule["parameters"]["required_status_checks"]
    assert sorted(check["context"] for check in checks) == sorted(expected)
    # 15368 is the GitHub Actions app: no other app can satisfy a check.
    assert {check["integration_id"] for check in checks} == {15368}


def test_main_names_each_check_option_that_would_weaken_it():
    """Named as false, so the PUT in the release guide sets them, whatever
    the live ruleset had before."""
    (rule,) = [rule for rule in load("protect-main.json")["rules"]
               if rule["type"] == "required_status_checks"]
    options = {key: value for key, value in rule["parameters"].items()
               if key != "required_status_checks"}
    assert options == {"strict_required_status_checks_policy": False,
                       "do_not_enforce_on_create": False}
