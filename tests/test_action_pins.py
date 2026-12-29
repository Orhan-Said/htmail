"""Every action the workflows use is pinned to a release commit.

A tag such as v7 can be moved to other code; a commit cannot. The comment
after each pin names the release the commit belongs to. tests.yml runs on
the self-hosted runners, which keep what a job leaves behind, so its pins
matter as much as release.yml's. A local action under .github/actions is
part of this repository, so its own contents are what need pinning.
"""
import re

import pytest
import yaml

from tests.paths import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"
# Every workflow in the folder, so one added later is checked too.
NAMES = sorted(path.name for path in WORKFLOWS.iterdir()
               if path.suffix in (".yml", ".yaml"))
# Each action's release and the commit that release's tag named, checked
# against the action's own repository on 2026-11-30. Both workflows could
# carry the same wrong commit and still agree with each other, so each pin
# is checked against this table. Moving to a new release means checking
# its tag again and changing the table with the pins.
RELEASES = {
    "actions/checkout": ("v7.0.1",
                         "3d3c42e5aac5ba805825da76410c181273ba90b1"),
    "actions/setup-python": ("v7.1.0",
                             "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"),
    "actions/upload-artifact": ("v7.0.2",
                                "cf430e030ddbb5b0abf93d22962f4752f3646cd9"),
    "actions/download-artifact": ("v8.0.2",
                                  "9000827ccba6bdab643e8b6fd33ac0654aef8333"),
}
# Both of these workflows check out the code and set up Python, so both
# pin these.
SHARED = {"actions/checkout", "actions/setup-python"}
SHARED_BY = ["release.yml", "tests.yml"]


def test_every_workflow_is_checked():
    assert set(SHARED_BY) <= set(NAMES)


def pins(name):
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    found = re.findall(r"^\s*(?:- )?uses: (\S+)(.*)$", text, re.MULTILINE)
    steps = [step for job in yaml.safe_load(text)["jobs"].values()
             for step in job["steps"] if "uses" in step]
    assert len(found) == len(steps), name
    return found


LOCAL = "./.github/actions/"


@pytest.mark.parametrize("name", NAMES)
def test_every_action_is_pinned_to_a_release_commit(name):
    for ref, rest in pins(name):
        if ref.startswith(LOCAL):
            assert rest == "", ref
            assert (REPO_ROOT / ref / "action.yml").is_file(), ref
            continue
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r" # v\d+\.\d+\.\d+", rest), ref


def test_every_local_action_pins_its_image_by_digest():
    actions = sorted((REPO_ROOT / ".github" / "actions").glob("*/action.yml"))
    assert [path.parent.name for path in actions] == ["pypi-publish"]
    for path in actions:
        runs = yaml.safe_load(path.read_text(encoding="utf-8"))["runs"]
        assert runs["using"] == "docker", path
        assert re.fullmatch(r"docker://[\w./-]+@sha256:[0-9a-f]{64}",
                            runs["image"]), path


def remote_pins(name):
    """Each action name with the (release, commit) pairs name pins it to."""
    found = {}
    for ref, rest in pins(name):
        if ref.startswith(LOCAL):
            continue
        action, commit = ref.split("@")
        release = rest.removeprefix(" # ")
        found = {**found, action: found.get(action, set()) | {
            (release, commit)}}
    return found


@pytest.mark.parametrize("name", NAMES)
def test_every_pin_is_the_commit_its_release_named(name):
    for action, seen in remote_pins(name).items():
        assert seen == {RELEASES[action]}, (action, seen)


def test_every_release_in_the_table_is_still_pinned():
    used = set().union(*(remote_pins(name) for name in NAMES))
    assert used == set(RELEASES)


@pytest.mark.parametrize("name", SHARED_BY)
def test_both_workflows_pin_the_actions_they_share(name):
    """Comparing the two workflows' pins says nothing about an action one
    of them stopped pinning."""
    assert SHARED <= set(remote_pins(name))
