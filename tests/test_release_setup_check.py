"""The release setup check: whether the repository settings the release
guide sets up are in place, the rulesets as their files say.

The answers come from gh api. These tests hand the check a fetch that
answers from a dict.
"""
import json
import os
import subprocess
import sys

import pytest
import yaml

from tests.github_answers import (
    ACTIONS,
    REPO,
    TOO_DEEP,
    answers,
    rc,
    too_deep_said,
    tool,
)
from tests.paths import REPO_ROOT

TESTS_JOBS = yaml.safe_load((REPO_ROOT / ".github" / "workflows" /
                             "tests.yml").read_text(encoding="utf-8"))["jobs"]

sc = tool("setup_check")
RULESET_DIR = REPO_ROOT / ".github" / "rulesets"
COMMITTED = {path.name: json.loads(path.read_text(encoding="utf-8"))
             for path in sorted(RULESET_DIR.glob("*.json"))}
WINDOWS = {"context": "windows locking", "integration_id": ACTIONS}


def with_checks(ruleset, change):
    """ruleset with change applied to its list of required checks."""
    return {**ruleset, "rules": [
        {**rule, "parameters": {
            **rule["parameters"], "required_status_checks": change(
                rule["parameters"]["required_status_checks"])}}
        if rule["type"] == "required_status_checks" else rule
        for rule in ruleset["rules"]]}


def with_windows(ruleset):
    """protect main as setup step 4 leaves it, with windows locking among
    its required checks once, whether or not the file has it yet."""
    return with_checks(ruleset, lambda checks: [
        *checks, *([] if WINDOWS in checks else [WINDOWS])])


def without_windows(ruleset):
    """protect main as it was before setup step 4."""
    return with_checks(ruleset, lambda checks: [
        check for check in checks if check != WINDOWS])


def required_contexts(ruleset):
    return [name for name, _ in rc.required_checks(ruleset)]


# The ruleset files once the setup in docs/releasing.md is done.
FILES = {**COMMITTED,
         "protect-main.json": with_windows(COMMITTED["protect-main.json"])}


# The parameters GitHub added to rules a ruleset file left them out of, as
# the live protect main returned them on 2026-12-01. update_allows_fetch_and_merge
# is the update rule's one parameter, at its documented default.
FILLED_IN = {
    "pull_request": {"allowed_merge_methods": ["merge", "squash", "rebase"],
                     "require_extra_approval_for_unattributed_changes": True,
                     "required_reviewers": []},
    "update": {"update_allows_fetch_and_merge": False},
}


def as_github_returns(ruleset, ruleset_id):
    """A ruleset the way GitHub returns it: the imported fields plus its
    own, and rule parameters with the ones GitHub fills in."""
    rules = [{**rule, "parameters": {**FILLED_IN[rule["type"]],
                                     **rule.get("parameters", {})}}
             if rule["type"] in FILLED_IN else rule
             for rule in ruleset["rules"]]
    return {**ruleset, "id": ruleset_id, "source_type": "Repository",
            "current_user_can_bypass": "always", "rules": rules}


def live_rules(file, change):
    """The answer path and GitHub's answer for file's live ruleset, with
    change applied to each of its rules."""
    index = list(FILES).index(file)
    live = as_github_returns(FILES[file], 100 + index)
    return f"rulesets/{100 + index}", {
        **live, "rules": [change(rule) for rule in live["rules"]]}


def with_parameters(rule_type, **parameters):
    """A change that sets parameters on each rule of rule_type."""
    def change(rule):
        if rule["type"] != rule_type:
            return rule
        return {**rule, "parameters": {**rule.get("parameters", {}),
                                       **parameters}}
    return change


# The rules GitHub lists for an environment: the refs it takes runs from
# and, for pypi, who has to approve its job.
REFS_RULE = {"id": 1, "type": "branch_policy"}
REVIEW_RULE = {"id": 2, "type": "required_reviewers",
               "prevent_self_review": False, "reviewers": [
                   {"type": "User", "reviewer": {"login": "owner"}}]}


def ready(files=FILES, **changes):
    """GitHub's answers for a repository set up as the guide says, with its
    rulesets as files has them and changes applied: a path mapped to None is
    one GitHub answers 404."""
    base = f"repos/{REPO}"
    table = {
        base: {"visibility": "public", "default_branch": "main"},
        f"{base}/actions/permissions": {"enabled": True,
                                        "allowed_actions": "all"},
        **{f"{base}/actions/workflows/{file}": {
            "id": index, "path": f".github/workflows/{file}",
            "state": "active"}
           for index, file in enumerate(("release.yml", "tests.yml"))},
        f"{base}/actions/permissions/artifact-and-log-retention": {
            "days": 90, "maximum_allowed_days": 400},
        f"{base}/actions/runners?per_page=100": {"total_count": 0,
                                                 "runners": []},
        f"{base}/actions/variables?per_page=30": {"total_count": 0,
                                                  "variables": []},
        f"{base}/private-vulnerability-reporting": {"enabled": True},
        f"{base}/immutable-releases": {"enabled": True,
                                       "enforced_by_owner": False},
        f"{base}/secret-scanning/alerts?per_page=1": [],
        f"{base}/dependabot/alerts?per_page=1": [],
        f"{base}/rulesets?per_page=100": [
            {"id": 100 + index, "name": ruleset["name"]}
            for index, ruleset in enumerate(files.values())],
    }
    for index, ruleset in enumerate(files.values()):
        table[f"{base}/rulesets/{100 + index}"] = as_github_returns(
            ruleset, 100 + index)
    for name, (rule, kind), rules in (
            ("pypi", ("v*", "tag"), [REFS_RULE, REVIEW_RULE]),
            ("testpypi", ("main", "branch"), [REFS_RULE])):
        table[f"{base}/environments/{name}"] = {
            "name": name, "protection_rules": rules,
            "deployment_branch_policy": {
                "protected_branches": False, "custom_branch_policies": True}}
        table[f"{base}/environments/{name}/deployment-branch-policies"
              "?per_page=100"] = {"total_count": 1, "branch_policies": [
                  {"id": 1, "name": rule, "type": kind}]}
    merged = {**table, **{f"{base}/{path}" if path else base: answer
                          for path, answer in changes.items()}}
    return answers({path: answer for path, answer in merged.items()
                    if answer is not None})


def problems(fetch, files=FILES):
    return sc.setup_problems(REPO, files, fetch)


class TestMatches:
    def test_a_key_on_either_side_alone_is_a_difference(self):
        """GitHub can add an option that weakens a rule, so a key the file
        does not name is not ignored."""
        assert rc.matches({"a": 1}, {"a": 1})
        assert not rc.matches({"a": 1}, {"a": 1, "b": 2})
        assert not rc.matches({"a": 1, "b": 2}, {"a": 1})

    def test_lists_match_in_any_order_but_not_in_any_length(self):
        assert rc.matches([{"type": "a"}, {"type": "b"}],
                          [{"type": "b"}, {"type": "a"}])
        assert not rc.matches([{"type": "a"}], [{"type": "a"}, {"type": "b"}])
        assert not rc.matches([], [{"actor_id": 5}])

    def test_values_match_by_type_too(self):
        assert not rc.matches(True, 1)
        assert not rc.matches({"a": 1}, [1])


class TestSetup:
    def test_a_repository_set_up_as_the_guide_says_passes(self):
        assert problems(ready()) == []

    def test_the_environments_are_the_ones_release_yml_names(self):
        jobs = yaml.safe_load((REPO_ROOT / ".github" / "workflows" /
                               "release.yml").read_text(encoding="utf-8"))
        named = {job["environment"]["name"]
                 for job in jobs["jobs"].values() if "environment" in job}
        assert set(sc.ENVIRONMENTS) == named == {"pypi", "testpypi"}

    def test_main_must_require_windows_locking(self):
        """Setup step 4 makes it required once the repository is public.
        The files before that step leave it out."""
        assert sc.WINDOWS_CHECK == (TESTS_JOBS["windows"]["name"], ACTIONS)
        before = {**COMMITTED, "protect-main.json": without_windows(
            COMMITTED["protect-main.json"])}
        assert problems(ready(files=before), before) == [
            ("protect main does not require windows locking; setup step 4 "
             "adds it")]

    def test_the_files_stand_for_the_setup_before_and_after_step_4(self):
        """Step 4 adds windows locking to protect-main.json, and these
        tests pass on both sides of it without an edit."""
        main = COMMITTED["protect-main.json"]
        for ruleset in (without_windows(main), with_windows(main)):
            assert required_contexts(with_windows(ruleset)).count(
                "windows locking") == 1
            assert "windows locking" not in required_contexts(
                without_windows(ruleset))

    def test_actions_turned_off_is_reported(self):
        """A pushed tag then starts no run, so nothing is released, and the
        guide then has the next version released."""
        fetch = ready(**{"actions/permissions": {"enabled": False}})
        assert problems(fetch) == [
            "GitHub Actions is off, so a pushed tag starts no workflow run"]

    @pytest.mark.parametrize(("allowed", "selected", "said"), [
        ("local_only", None, ("GitHub Actions allows only local actions, "
                              "not the GitHub-owned ones the workflows use")),
        ("selected", {"github_owned_allowed": False, "verified_allowed": True,
                      "patterns_allowed": []},
         ("GitHub Actions allows selected actions, without the GitHub-owned "
          "ones the workflows use")),
        ("some", None, ("GitHub Actions allows some actions, a setting this "
                        "check does not know")),
        (None, None, ("actions: GitHub's answer for the Actions setting has "
                      "no allowed_actions")),
        ("selected", {"verified_allowed": True},
         ("actions: GitHub's answer for the selected actions has no "
          "github_owned_allowed")),
        # GitHub applies a ! pattern last, over every other setting.
        ("selected", {"github_owned_allowed": True,
                      "patterns_allowed": ["octo-org/*", " !actions/* "]},
         ("GitHub Actions blocks the actions that match !actions/*, and the "
          "setup blocks no actions")),
        ("selected", {"github_owned_allowed": True,
                      "patterns_allowed": "!actions/*"},
         ("actions: GitHub's answer for the selected actions has no list of "
          "patterns_allowed")),
        ("selected", {"github_owned_allowed": True, "patterns_allowed": [7]},
         ("actions: GitHub's answer for the selected actions has no list of "
          "patterns_allowed"))],
        ids=["local", "selected", "unknown", "missing", "selected-missing",
             "blocked", "patterns-text", "patterns-number"])
    def test_actions_the_workflows_cannot_use_are_reported(
            self, allowed, selected, said):
        """Each workflow step uses a GitHub-owned action, which GitHub
        then does not run."""
        fetch = ready(**{
            "actions/permissions": {"enabled": True,
                                    "allowed_actions": allowed},
            "actions/permissions/selected-actions": selected})
        assert problems(fetch) == [said]

    @pytest.mark.parametrize("patterns", [
        {"patterns_allowed": []}, {"patterns_allowed": None}, {},
        {"patterns_allowed": ["octo-org/*"]}],
        ids=["none", "null", "missing", "allowed"])
    def test_selected_actions_with_the_github_owned_ones_pass(self, patterns):
        fetch = ready(**{
            "actions/permissions": {"enabled": True,
                                    "allowed_actions": "selected"},
            "actions/permissions/selected-actions": {
                "github_owned_allowed": True, "verified_allowed": False,
                **patterns}})
        assert problems(fetch) == []

    @pytest.mark.parametrize("file", ["release.yml", "tests.yml"])
    @pytest.mark.parametrize("state", ["disabled_manually",
                                       "disabled_inactivity"])
    def test_a_workflow_that_is_not_active_is_reported(self, file, state):
        fetch = ready(**{f"actions/workflows/{file}": {
            "id": 1, "path": f".github/workflows/{file}", "state": state}})
        assert problems(fetch) == [
            f"workflow {file} is {state}, so a push starts no run of it"]

    def test_a_private_repository_is_reported(self):
        assert problems(ready(**{"": {"visibility": "private",
                                      "default_branch": "main"}})) == [
            "the repository is private, not public"]

    def test_a_default_branch_other_than_main_is_reported(self):
        """protect main covers the default branch, and the release takes
        only a commit on main whose push run tests.yml made there."""
        assert problems(ready(**{"": {"visibility": "public",
                                      "default_branch": "master"}})) == [
            "the default branch is master, not main"]

    def test_artifacts_kept_too_briefly_for_a_re_run_are_reported(self):
        """A failed upload is re-run with the build's own files, for up to
        the 14 days PyPI still takes files for a release. Those 14 days
        start at the first upload, after the build, so 14 days of
        retention is a day short."""
        def kept(days, maximum=400):
            return problems(ready(**{
                "actions/permissions/artifact-and-log-retention": {
                    "days": days, "maximum_allowed_days": maximum}}))

        assert kept(7) == [
            ("workflow artifacts are kept for 7 days, fewer than the 15 a "
             "re-run of a failed upload can need")]
        assert kept(14) == [
            ("workflow artifacts are kept for 14 days, fewer than the 15 a "
             "re-run of a failed upload can need")]
        assert kept(15) == []

    def test_a_policy_that_caps_retention_lower_is_reported(self):
        """An organization or enterprise policy can allow fewer days than
        the repository asks for."""
        fetch = ready(**{"actions/permissions/artifact-and-log-retention": {
            "days": 90, "maximum_allowed_days": 7}})
        assert problems(fetch) == [
            ("workflow artifacts are kept for 7 days, fewer than the 15 a "
             "re-run of a failed upload can need")]
        fetch = ready(**{"actions/permissions/artifact-and-log-retention": {
            "days": 90}})
        assert problems(fetch) == [
            ("artifact retention: GitHub's answer for the retention setting "
             "has no maximum_allowed_days")]

    def test_lists_longer_than_one_page_are_refused_rather_than_cut(self):
        fetch = ready(**{
            "actions/runners?per_page=100": {
                "total_count": 101, "runners": [{"name": "r"}] * 100},
            "environments/pypi/deployment-branch-policies?per_page=100": {
                "total_count": 2, "branch_policies": [
                    {"name": "v*", "type": "tag"}]},
            "rulesets?per_page=100": [{"id": n, "name": f"r{n}"}
                                      for n in range(100)]})
        assert problems(fetch) == [
            ("runners: the repository has 101 self-hosted runners and this "
             "check reads only the first 100"),
            ("environment pypi: the repository has 2 deployment rules for "
             "pypi and this check reads only the first 1"),
            *[(f"ruleset {file}: the repository has 100 or more rulesets "
               "and this check reads only the first 100") for file in FILES]]

    def test_an_answer_missing_a_field_is_reported_not_a_crash(self):
        """The other questions are still asked."""
        fetch = ready(**{
            "actions/permissions/artifact-and-log-retention": {"days": None},
            "actions/runners?per_page=100": {"runners": []},
            "environments/pypi/deployment-branch-policies?per_page=100": {
                "branch_policies": []}})
        assert problems(fetch) == [
            ("artifact retention: GitHub's answer for the retention setting "
             "has no days"),
            ("runners: GitHub's answer for self-hosted runners has no "
             "total_count"),
            ("environment pypi: GitHub's answer for deployment rules for pypi "
             "has no total_count")]

    @pytest.mark.parametrize("path, answer, reported", [
        ("", {"visibility": "public"},
         ("repository: GitHub's answer for the repository has no "
          "default_branch")),
        ("", {"visibility": None, "default_branch": "main"},
         "repository: GitHub's answer for the repository has no visibility"),
        ("actions/runners?per_page=100", {"total_count": 1, "runners": [{}]},
         "runners: GitHub's answer for a self-hosted runner has no name"),
        ("actions/variables?per_page=30",
         {"total_count": 1, "variables": [None]},
         "runners: GitHub's answer for a variable has no name"),
        ("environments/testpypi", ["testpypi"],
         ("environment testpypi: GitHub's answer for environment testpypi is "
          "not an object")),
        ("environments/testpypi", {"name": "testpypi",
                                   "deployment_branch_policy": "main"},
         ("environment testpypi: GitHub's answer for environment testpypi has "
          "no deployment_branch_policy")),
        ("environments/pypi/deployment-branch-policies?per_page=100",
         {"total_count": 1, "branch_policies": [{"type": "tag"}]},
         ("environment pypi: GitHub's answer for a deployment rule for pypi "
          "has no name")),
        ("environments/pypi/deployment-branch-policies?per_page=100",
         {"total_count": 1, "branch_policies": [{"name": "v*", "type": None}]},
         ("environment pypi: GitHub's answer for a deployment rule for pypi "
          "has no type")),
        ("private-vulnerability-reporting", {},
         ("private vulnerability reporting: GitHub's answer for private "
          "vulnerability reporting has no enabled")),
        ("actions/permissions", {"enabled": "true"},
         "actions: GitHub's answer for the Actions setting has no enabled"),
        ("actions/workflows/release.yml", {"state": None},
         "workflow release.yml: GitHub's answer for release.yml has no state"),
        ("actions/workflows/tests.yml", None,
         (f"workflow tests.yml: gh api repos/{REPO}/actions/workflows/"
          "tests.yml: Not Found (HTTP 404)")),
    ])
    def test_an_answer_without_a_field_it_reads_is_reported_not_a_crash(
            self, path, answer, reported):
        """The other questions are still asked."""
        assert problems(ready(**{path: answer})) == [reported]

    def test_ruleset_answers_without_their_fields_are_reported(self):
        summaries = [{"id": 100 + index, "name": ruleset["name"]}
                     for index, ruleset in enumerate(FILES.values())]
        fetch = ready(**{"rulesets?per_page=100": {"message": "busy"}})
        assert problems(fetch) == [
            f"ruleset {file}: GitHub's answer for rulesets is not a list"
            for file in FILES]
        main = list(FILES).index("protect-main.json")
        fetch = ready(**{"rulesets?per_page=100": [
            {**summary, "id": None} if index == main else summary
            for index, summary in enumerate(summaries)]})
        assert problems(fetch) == [
            "ruleset protect-main.json: GitHub's answer for rulesets has no id"]
        fetch = ready(**{f"rulesets/{100 + main}": ["busy"]})
        assert problems(fetch) == [
            ("ruleset protect-main.json: GitHub's answer for the live "
             "ruleset is not an object")]

    def test_self_hosted_runners_and_their_variables_are_reported(self):
        fetch = ready(**{
            "actions/runners?per_page=100": {
                "total_count": 1, "runners": [{"name": "studio-linux-1"}]},
            "actions/variables?per_page=30": {
                "total_count": 2, "variables": [{"name": "LINUX_RUNNER"},
                                                {"name": "OTHER"}]},
        })
        assert problems(fetch) == [
            "the self-hosted runner studio-linux-1 is still registered",
            "the variable LINUX_RUNNER still names a self-hosted runner"]

    def test_a_missing_environment_is_reported_and_the_rest_still_checked(
            self):
        fetch = ready(**{"environments/pypi": None,
                         "private-vulnerability-reporting": {
                             "enabled": False}})
        assert problems(fetch) == [
            (f"environment pypi: gh api repos/{REPO}/environments/pypi: "
             "Not Found (HTTP 404)"),
            (f"approval of uploads to PyPI: gh api repos/{REPO}/environments/"
             "pypi: Not Found (HTTP 404)"),
            "private vulnerability reporting is off"]

    def test_an_environment_open_to_every_branch_is_reported(self):
        fetch = ready(**{"environments/pypi": {
            "name": "pypi", "deployment_branch_policy": None,
            "protection_rules": [REVIEW_RULE]}})
        assert problems(fetch) == [
            ("environment pypi takes runs from any branch or tag, "
             "not only v* (tag)")]

    def test_an_environment_with_other_rules_is_reported(self):
        fetch = ready(**{
            "environments/pypi/deployment-branch-policies?per_page=100": {
                "total_count": 2, "branch_policies": [
                    {"name": "v*", "type": "tag"},
                    {"name": "main", "type": "branch"}]}})
        assert problems(fetch) == [
            ("environment pypi takes runs from main (branch), v* (tag), "
             "not only v* (tag)")]

    def test_a_ruleset_that_was_never_imported_is_reported(self):
        summaries = [{"id": 100 + index, "name": ruleset["name"]}
                     for index, ruleset in enumerate(FILES.values())
                     if ruleset["name"] != "release tags: never move"]
        assert problems(ready(**{"rulesets?per_page=100": summaries})) == [
            ("ruleset release-tags-freeze.json: no live ruleset is named "
             "'release tags: never move'")]

    @pytest.mark.parametrize("file", list(FILES))
    @pytest.mark.parametrize("live", ["absent", "disabled"])
    def test_a_missing_ruleset_file_is_reported_whatever_its_live_ruleset(
            self, file, live):
        """Each live ruleset is compared with its file, so without the file
        a live ruleset that is gone, or no longer enforced, would pass."""
        files = {name: ruleset for name, ruleset in FILES.items()
                 if name != file}
        index = list(FILES).index(file)
        fetch = (ready(files) if live == "absent" else ready(**{
            f"rulesets/{100 + index}": {
                **as_github_returns(FILES[file], 100 + index),
                "enforcement": "disabled"}}))
        assert problems(fetch, files) == [
            (f"ruleset {file}: there is no such file, so its live ruleset "
             "goes unchecked")]

    def test_a_file_field_the_check_does_not_compare_is_reported(self):
        """The file is what the setup imports, and a field of it that is
        never compared could be anything in GitHub."""
        freeze = {**FILES["release-tags-freeze.json"],
                  "allow_force_pushes": True}
        files = {**FILES, "release-tags-freeze.json": freeze}
        assert problems(ready(files), files) == [
            ("ruleset release-tags-freeze.json: the file has "
             "allow_force_pushes, which the check does not compare")]

    @pytest.mark.parametrize("file", ["release-tags-freeze.json",
                                      "protect-main.json"])
    @pytest.mark.parametrize("field", ["name", "rules", "bypass_actors"])
    def test_a_file_without_a_field_it_compares_is_reported_not_a_crash(
            self, file, field):
        """A KeyError would end the setup check and hide the rest. A file
        without its name names no live ruleset to look up, and protect main
        without its rules names no check for the Windows step to find."""
        ruleset = {key: value for key, value in FILES[file].items()
                   if key != field}
        files = {**FILES, file: ruleset}
        windows = (["windows locking: the ruleset has no list of typed rules"]
                   if (file, field) == ("protect-main.json", "rules") else [])
        assert problems(ready(), files) == [
            f"ruleset {file}: the file has no {field}", *windows]

    @pytest.mark.parametrize("content", [None, 5, ["rules"], "rules"])
    def test_a_file_that_is_not_an_object_is_reported_not_a_crash(
            self, content):
        """json.loads gives whatever the file holds, and a TypeError would
        end the setup check and hide the rest."""
        files = {**FILES, "release-tags-freeze.json": content}
        assert problems(ready(), files) == [
            "ruleset release-tags-freeze.json: the file is not a JSON object"]

    @pytest.mark.parametrize("name", ["", 5, None, ["release tags"]])
    def test_a_file_whose_name_is_not_a_name_looks_up_no_ruleset(self, name):
        """A name that is empty or not a string names no live ruleset, so
        asking GitHub for one would report a lookup, not the file."""
        freeze = {**FILES["release-tags-freeze.json"], "name": name}
        files = {**FILES, "release-tags-freeze.json": freeze}
        assert problems(ready(), files) == [
            ("ruleset release-tags-freeze.json: the file has a name that is "
             "empty or not a string")]

    def test_a_failed_lookup_does_not_hide_the_file_s_own_faults(self):
        """One failed question does not hide the answers to the rest."""
        freeze = {**FILES["release-tags-freeze.json"],
                  "allow_force_pushes": True}
        files = {**FILES, "release-tags-freeze.json": freeze}
        summaries = [{"id": 100 + index, "name": ruleset["name"]}
                     for index, ruleset in enumerate(FILES.values())
                     if ruleset["name"] != freeze["name"]]
        assert problems(ready(**{"rulesets?per_page=100": summaries}),
                        files) == [
            ("ruleset release-tags-freeze.json: the file has "
             "allow_force_pushes, which the check does not compare"),
            ("ruleset release-tags-freeze.json: no live ruleset is named "
             "'release tags: never move'")]

    def test_a_live_ruleset_weaker_than_its_file_is_reported(self):
        index = list(FILES).index("release-tags-freeze.json")
        loose = as_github_returns(FILES["release-tags-freeze.json"],
                                  100 + index)
        fetch = ready(**{f"rulesets/{100 + index}": {
            **loose, "enforcement": "disabled",
            "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole",
                               "bypass_mode": "always"}]}})
        assert problems(fetch) == [
            ("ruleset release-tags-freeze.json: the live enforcement differs "
             "from the file"),
            ("ruleset release-tags-freeze.json: the live bypass_actors "
             "differs from the file")]

    def test_a_live_ruleset_with_a_weakening_option_on_is_reported(self):
        fetch = ready(**dict([
            live_rules("protect-main.json", with_parameters(
                "required_status_checks", do_not_enforce_on_create=True)),
            live_rules("release-tags-freeze.json", with_parameters(
                "update", update_allows_fetch_and_merge=True))]))
        assert problems(fetch) == [
            "ruleset protect-main.json: the live rules differs from the file",
            ("ruleset release-tags-freeze.json: the live rules differs from "
             "the file")]

    def test_an_option_github_fills_in_at_another_value_is_reported(self):
        """The file leaves this one out; GitHub's own value weakens nothing,
        and any other does."""
        fetch = ready(**dict([live_rules("protect-main.json", with_parameters(
            "pull_request",
            require_extra_approval_for_unattributed_changes=False))]))
        assert problems(fetch) == [
            "ruleset protect-main.json: the live rules differs from the file"]

    def test_an_option_no_file_or_default_names_is_reported(self):
        """A new option GitHub adds could turn a rule off, so one the check
        has never seen is a difference, not noise."""
        fetch = ready(**dict([live_rules("protect-main.json", with_parameters(
            "required_status_checks", skip_for_admins=True))]))
        assert problems(fetch) == [
            "ruleset protect-main.json: the live rules differs from the file"]

    def test_a_rule_type_that_is_not_a_name_is_reported_not_a_crash(self):
        """A list cannot look up GitHub's defaults."""
        def listed(rule):
            return {**rule, "type": [rule["type"]]} if rule["type"] == (
                "update") else rule

        assert rc.without_defaults([{"type": ["update"], "parameters": {
            "update_allows_fetch_and_merge": False}}]) == [{
                "type": ["update"], "parameters": {
                    "update_allows_fetch_and_merge": False}}]
        fetch = ready(**dict([live_rules("release-tags-freeze.json", listed)]))
        assert problems(fetch) == [
            ("ruleset release-tags-freeze.json: the live rules differs from "
             "the file")]

    def test_an_extra_condition_is_reported(self):
        index = list(FILES).index("release-tags-freeze.json")
        live = as_github_returns(FILES["release-tags-freeze.json"],
                                 100 + index)
        conditions = {**live["conditions"],
                      "repository_property": {"include": [], "exclude": []}}
        fetch = ready(**{f"rulesets/{100 + index}": {
            **live, "conditions": conditions}})
        assert problems(fetch) == [
            ("ruleset release-tags-freeze.json: the live conditions differs "
             "from the file")]

    def test_an_option_github_returns_without_its_default_passes(self):
        """GitHub may leave out an option at its default instead of naming
        it, on the update rule of a tag ruleset or on the checks rule."""
        def bare(rule):
            if rule["type"] == "update":
                return {"type": "update"}
            if rule["type"] == "required_status_checks":
                kept = {key: value for key, value in rule["parameters"].items()
                        if key != "do_not_enforce_on_create"}
                return {**rule, "parameters": kept}
            return rule

        fetch = ready(**dict([live_rules("release-tags-freeze.json", bare),
                              live_rules("protect-main.json", bare)]))
        assert problems(fetch) == []

    def test_a_main_ruleset_missing_a_required_check_is_reported(self):
        index = list(FILES).index("protect-main.json")
        current = FILES["protect-main.json"]
        older = {**current, "rules": [
            {**rule, "parameters": {
                **rule["parameters"], "required_status_checks":
                rule["parameters"]["required_status_checks"][:-1]}}
            if rule["type"] == "required_status_checks" else rule
            for rule in current["rules"]]}
        fetch = ready(**{f"rulesets/{100 + index}": as_github_returns(
            older, 100 + index)})
        assert problems(fetch) == [
            "ruleset protect-main.json: the live rules differs from the file"]


class TestSetupCommand:
    @pytest.fixture
    def rulesets(self, tmp_path):
        """A folder of the ruleset files as the finished setup has them."""
        for name, ruleset in FILES.items():
            (tmp_path / name).write_text(json.dumps(ruleset), encoding="utf-8")
        return str(tmp_path)

    def test_it_passes_a_ready_repository(self, monkeypatch, capsys,
                                          rulesets):
        monkeypatch.setattr(rc, "gh_api", ready())
        assert sc.main(["--repo", REPO, "--rulesets", rulesets]) == 0
        assert capsys.readouterr().out == (
            f"release setup: {REPO} is set up as docs/releasing.md says\n")

    def test_it_lists_every_problem(self, monkeypatch, capsys, rulesets):
        monkeypatch.setattr(rc, "gh_api", ready(**{
            "": {"visibility": "private", "default_branch": "main"},
            "private-vulnerability-reporting": None}))
        assert sc.main(["--repo", REPO, "--rulesets", rulesets]) == 1
        assert capsys.readouterr().err == (
            f"release setup: {REPO} is not set up for a release:\n"
            "- the repository is private, not public\n"
            f"- private vulnerability reporting: gh api repos/{REPO}/"
            "private-vulnerability-reporting: Not Found (HTTP 404)\n")

    def test_a_folder_without_the_ruleset_files_is_reported_with_the_rest(
            self, monkeypatch, capsys, tmp_path):
        monkeypatch.setattr(rc, "gh_api", ready(**{
            "": {"visibility": "private", "default_branch": "main"}}))
        empty = tmp_path / "empty"
        empty.mkdir()
        assert sc.main(["--repo", REPO, "--rulesets", str(empty)]) == 1
        assert capsys.readouterr().err == (
            f"release setup: {REPO} is not set up for a release:\n"
            "- the repository is private, not public\n" + "".join(
                f"- ruleset {file}: there is no such file, so its live "
                "ruleset goes unchecked\n" for file in sorted(FILES)))

    def test_a_file_that_is_not_utf_8_json_is_reported_with_the_rest(
            self, monkeypatch, capsys, rulesets, tmp_path):
        (tmp_path / "protect-main.json").write_bytes(b"\xff{}")
        (tmp_path / "release-tags-freeze.json").write_bytes(b"{")
        monkeypatch.setattr(rc, "gh_api", ready(**{
            "": {"visibility": "private", "default_branch": "main"}}))
        assert sc.main(["--repo", REPO, "--rulesets", rulesets]) == 1
        assert capsys.readouterr().err == (
            f"release setup: {REPO} is not set up for a release:\n"
            "- the repository is private, not public\n"
            "- ruleset protect-main.json: the file is not UTF-8 JSON: "
            "'utf-8' codec can't decode byte 0xff in position 0: invalid "
            "start byte\n"
            "- ruleset release-tags-freeze.json: the file is not UTF-8 JSON: "
            "Expecting property name enclosed in double quotes: line 1 "
            "column 2 (char 1)\n")

    def test_a_file_too_deep_for_json_is_reported_with_the_rest(
            self, monkeypatch, capsys, rulesets, tmp_path):
        """json raises RecursionError, not a ValueError, for a file nested
        deeper than Python's recursion limit."""
        (tmp_path / "protect-main.json").write_text(TOO_DEEP,
                                                    encoding="utf-8")
        monkeypatch.setattr(rc, "gh_api", ready(**{
            "": {"visibility": "private", "default_branch": "main"}}))
        assert sc.main(["--repo", REPO, "--rulesets", rulesets]) == 1
        assert capsys.readouterr().err == (
            f"release setup: {REPO} is not set up for a release:\n"
            "- the repository is private, not public\n"
            "- ruleset protect-main.json: the file is not UTF-8 JSON: "
            f"{too_deep_said()}\n")

    def test_a_file_it_cannot_read_is_reported_with_the_rest(
            self, monkeypatch, capsys, rulesets, tmp_path):
        """A folder named like a ruleset file cannot be read: the check
        says so and goes on with its other questions."""
        unreadable = tmp_path / "protect-main.json"
        unreadable.unlink()
        unreadable.mkdir()
        try:
            unreadable.read_text(encoding="utf-8")
        except OSError as exc:
            said = str(exc)
        monkeypatch.setattr(rc, "gh_api", ready(**{
            "": {"visibility": "private", "default_branch": "main"}}))
        assert sc.main(["--repo", REPO, "--rulesets", rulesets]) == 1
        assert capsys.readouterr().err == (
            f"release setup: {REPO} is not set up for a release:\n"
            "- the repository is private, not public\n"
            f"- ruleset protect-main.json: the file could not be read: "
            f"{said}\n")


# Prints the RULESETS of the file named as its argument, without running
# its main.
SHOW_RULESETS = ("import runpy, sys\n"
                 "print(runpy.run_path(sys.argv[1])['RULESETS'])\n")


@pytest.mark.parametrize(("flags", "safe"), [(["-P"], {}),
                                             ([], {"PYTHONSAFEPATH": "1"})],
                         ids=["-P", "PYTHONSAFEPATH"])
def test_it_finds_release_check_with_its_directory_off_the_path(
        tmp_path, flags, safe):
    """-P and PYTHONSAFEPATH keep the script's own directory, where
    release_check.py is, off sys.path. Run from another folder, it still
    compares the checkout's ruleset files unless told which."""
    script = str(REPO_ROOT / "tools" / "setup_check.py")
    env = {**os.environ, **safe}
    done = subprocess.run([sys.executable, *flags, script, "--help"],
                          cwd=tmp_path, env=env, capture_output=True,
                          text=True, timeout=30, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("usage: setup_check")
    shown = subprocess.run(
        [sys.executable, *flags, "-c", SHOW_RULESETS, script], cwd=tmp_path,
        env=env, capture_output=True, text=True, timeout=30, check=False)
    assert shown.returncode == 0, shown.stderr
    assert shown.stdout == f"{REPO_ROOT / '.github' / 'rulesets'}\n"
