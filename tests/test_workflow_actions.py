"""The workflows use only GitHub-owned actions and local actions under
.github/actions, so the setup check need ask only that GitHub allows the
GitHub-owned ones.

GitHub's runner joins a local action's path to the checkout without
normalising it, so ./.github/actions/../../elsewhere runs an action from
elsewhere, and so does a symlink under .github/actions. Each local path is
resolved, and the action file it names is read like the rest.
"""
import os
from pathlib import Path

import yaml

from tests.paths import REPO_ROOT

GITHUB = REPO_ROOT / ".github"


def uses(node) -> list[str]:
    """Every uses: in a workflow or action file's YAML."""
    if isinstance(node, dict):
        return [*([node["uses"]] if "uses" in node else []),
                *(used for value in node.values() for used in uses(value))]
    if isinstance(node, list):
        return [used for item in node for used in uses(item)]
    return []


def action_file(folder: Path) -> Path:
    """The action file in folder, which must have exactly one."""
    found = [folder / name for name in ("action.yml", "action.yaml")
             if (folder / name).is_file()]
    assert len(found) == 1, (
        f"{folder} has {len(found)} action files, not one")
    return found[0]


def test_the_workflows_use_only_github_owned_and_local_actions():
    # A symlink could name an action anywhere. These are checked before
    # anything is resolved: a symlinked .github or .github/actions would
    # move the whole walk into its target.
    assert [path for path in (GITHUB, GITHUB / "actions")
            if path.is_symlink()] == []
    assert [Path(top, name) for top, folders, files
            in os.walk(GITHUB / "actions")
            for name in [*folders, *files] if Path(top, name).is_symlink()] == []
    actions = (GITHUB / "actions").resolve()
    files = {*(GITHUB / "workflows").glob("*.yml"),
             *(GITHUB / "workflows").glob("*.yaml"),
             *actions.rglob("action.y*ml")}
    used = {action for file in files for action in uses(
        yaml.safe_load(file.read_text(encoding="utf-8")))}
    local = {action for action in used if action.startswith("./")}
    for action in local:
        assert ".." not in action.split("/"), action
        folder = (REPO_ROOT / action).resolve()
        assert folder.is_relative_to(actions), action
        assert action_file(folder) in files, action
    kinds = {"GitHub-owned" if action.startswith("actions/") else
             "local" if action in local else action for action in used}
    assert kinds == {"GitHub-owned", "local"}
