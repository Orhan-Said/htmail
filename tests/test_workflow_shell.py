"""run_step runs a script as a Linux runner runs a run step that sets no
shell: GitHub writes the script to a file and runs bash -e on it, with no
pipefail."""
import yaml

from tests.paths import REPO_ROOT
from tests.workflow_shell import run_step

WORKFLOW = yaml.safe_load(
    (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"))
ENV = {"PATH": "/usr/bin:/bin"}


def test_a_step_goes_on_past_a_pipeline_whose_first_command_fails():
    """Without pipefail a pipeline's status is its last command's."""
    result = run_step("false | true\necho after\n", ENV)
    assert (result.returncode, result.stdout) == (0, "after\n")


def test_a_step_stops_at_a_command_that_fails():
    result = run_step("false\necho after\n", ENV)
    assert (result.returncode, result.stdout) == (1, "")


def test_a_step_runs_from_a_script_file():
    """$0 names the file GitHub wrote the script to, not bash."""
    result = run_step('cat "$0"\n', ENV)
    assert (result.returncode, result.stdout) == (0, 'cat "$0"\n')


def test_release_yml_leaves_each_step_s_shell_to_github():
    """run_step models the shell a step gets when nothing sets one, so a
    shell or a defaults key in release.yml would have the tests run its
    steps in another shell than GitHub does."""
    assert "defaults" not in WORKFLOW
    assert [name for name, job in WORKFLOW["jobs"].items()
            if "defaults" in job] == []
    assert [(name, step.get("name")) for name, job in WORKFLOW["jobs"].items()
            for step in job["steps"] if "shell" in step] == []
