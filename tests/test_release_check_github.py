"""The release check that asks GitHub whether main's required checks passed
on the tagged commit: in the latest run tests.yml made when that commit was
pushed to main, which must have finished with success.

The answers come from gh api. These tests hand the functions a fetch that
answers from a dict, except one that runs a stand-in gh on PATH.
"""
import json

import pytest

from tests.github_answers import (
    ACTIONS,
    ATTEMPT,
    REPO,
    RUN,
    RUN_PATH,
    RUNS_PATH,
    SHA,
    SUITE,
    TESTS_YML,
    TESTS_YML_ANSWER,
    TESTS_YML_PATH,
    TOO_DEEP,
    answers,
    at,
    job,
    jobs_page,
    nested,
    rc,
    too_deep_said,
    workflow_run,
)
from tests.paths import REPO_ROOT

RULESET = {
    "name": "protect main",
    "rules": [
        {"type": "deletion"},
        {"type": "required_status_checks", "parameters": {
            "required_status_checks": [
                {"context": "lint", "integration_id": ACTIONS},
                {"context": "browser tests", "integration_id": ACTIONS},
            ]}},
    ],
}


def check_run(run_id, name, started, conclusion="success"):
    """A check run in suite SUITE, as GitHub lists the check runs of a
    workflow run's jobs."""
    return {"id": run_id, "name": name, "status": "completed",
            "conclusion": conclusion, "app": {"id": ACTIONS},
            "check_suite": {"id": SUITE}, "started_at": started}


class TestRequiredChecks:
    def test_the_ruleset_names_the_checks_and_their_app(self):
        assert rc.required_checks(RULESET) == [("lint", ACTIONS),
                                               ("browser tests", ACTIONS)]

    def test_a_ruleset_without_required_checks_is_refused(self):
        with pytest.raises(rc.ReleaseCheckError, match="no required checks"):
            rc.required_checks({"rules": [{"type": "deletion"}]})

    def test_a_ruleset_that_requires_no_checks_is_refused(self):
        """An empty list would let every commit through."""
        ruleset = {"rules": [{"type": "required_status_checks", "parameters": {
            "required_status_checks": []}}]}
        with pytest.raises(rc.ReleaseCheckError, match="requires no checks"):
            rc.required_checks(ruleset)

    @pytest.mark.parametrize("ruleset", [
        None, [], {}, {"rules": None}, {"rules": "required_status_checks"},
        {"rules": [None]}, {"rules": [{"parameters": {}}]},
        {"rules": [{"type": 5}]}])
    def test_a_ruleset_without_a_list_of_typed_rules_is_refused_not_a_crash(
            self, ruleset):
        """The checks and setup commands catch only ReleaseCheckError, so a
        KeyError or TypeError would end either with a traceback."""
        with pytest.raises(rc.ReleaseCheckError,
                           match="the ruleset has no list of typed rules"):
            rc.required_checks(ruleset)

    @pytest.mark.parametrize("parameters", [
        ..., None, [], {}, {"required_status_checks": None},
        {"required_status_checks": {"context": "lint"}}])
    def test_a_checks_rule_without_a_list_of_checks_is_refused_not_a_crash(
            self, parameters):
        rule = {"type": "required_status_checks",
                **({} if parameters is ... else {"parameters": parameters})}
        with pytest.raises(rc.ReleaseCheckError, match=(
                "the required checks rule of the ruleset has no list of "
                "checks")):
            rc.required_checks({"rules": [rule]})

    @pytest.mark.parametrize("app", [True, "15368", None])
    def test_an_app_that_is_not_an_id_is_refused(self, app):
        ruleset = {"rules": [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "lint",
                                        "integration_id": app}]}}]}
        with pytest.raises(rc.ReleaseCheckError, match="lint names no app"):
            rc.required_checks(ruleset)

    def test_a_check_without_its_app_is_refused(self):
        """Without the app, a check run of that name from any GitHub App
        would count."""
        ruleset = {"rules": [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "lint"}]}}]}
        with pytest.raises(rc.ReleaseCheckError, match="lint names no app"):
            rc.required_checks(ruleset)

    @pytest.mark.parametrize("check", [{"integration_id": ACTIONS},
                                       {"context": None,
                                        "integration_id": ACTIONS},
                                       {"context": "",
                                        "integration_id": ACTIONS},
                                       {"context": 5, "integration_id": ACTIONS},
                                       "lint"])
    def test_a_check_without_its_name_is_refused_not_a_crash(self, check):
        ruleset = {"rules": [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [check]}}]}
        with pytest.raises(rc.ReleaseCheckError,
                           match="a check the ruleset requires has no name"):
            rc.required_checks(ruleset)


ON_MAIN = (workflow_run(),)


class TestUnpassedChecks:
    REQUIRED = (("lint", ACTIONS), ("browser tests", ACTIONS))

    def unpassed(self, jobs, required=REQUIRED):
        return rc.unpassed_checks(required, workflow_run(), jobs)

    def test_nothing_is_reported_when_every_check_succeeded(self):
        jobs = [job(1, "lint"), job(2, "browser tests"),
                job(3, "other", "failure")]
        assert self.unpassed(jobs) == []

    def test_a_check_with_no_job_is_reported(self):
        assert self.unpassed([job(1, "lint")]) == ["browser tests: no job"]

    def test_a_job_still_running_is_reported(self):
        jobs = [job(1, "lint", None, "in_progress"), job(2, "browser tests")]
        assert self.unpassed(jobs) == ["lint: in_progress"]

    def test_a_failed_or_skipped_job_is_reported(self):
        jobs = [job(1, "lint", "failure"), job(2, "browser tests", "skipped")]
        assert self.unpassed(jobs) == ["lint: failure",
                                       "browser tests: skipped"]

    @pytest.mark.parametrize("conclusion", [5, ["failure"], nested(100_000)],
                             ids=["number", "list", "deep"])
    def test_a_conclusion_that_is_not_text_is_refused_not_a_crash(
            self, conclusion):
        """Python 3.14 decodes a list nested 100,000 deep, which no message
        can print."""
        jobs = [job(1, "lint", conclusion), job(2, "browser tests")]
        with pytest.raises(rc.ReleaseCheckError, match=(
                "^GitHub's answer for job lint has no conclusion$")):
            self.unpassed(jobs)

    def test_a_job_the_attempt_reused_counts_like_one_it_ran(self):
        """Re-run failed jobs gives the jobs that passed a new ID in the new
        attempt, with the start time of the run they came from. Each job
        of the attempt is there once, so no start times are compared."""
        jobs = [{**job(9, "lint"), "started_at": at(30)},
                {**job(5, "browser tests"), "started_at": at(30)}]
        assert self.unpassed(jobs) == []

    @pytest.mark.parametrize(("run_id", "attempt"), [(8, ATTEMPT),
                                                    (RUN, ATTEMPT - 1)])
    def test_a_job_of_another_run_or_attempt_is_refused(self, run_id,
                                                        attempt):
        """GitHub was asked for this attempt's jobs, so any other job means
        the answer is not what it seems."""
        jobs = [job(1, "lint", run_id=run_id, attempt=attempt),
                job(2, "browser tests")]
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"job 1 is of run {run_id} attempt {attempt}, not run {RUN} "
                f"attempt {ATTEMPT}")):
            self.unpassed(jobs)

    @pytest.mark.parametrize("ident", [None, "1", nested(100_000)],
                             ids=["null", "text", "deep"])
    def test_a_job_without_an_id_is_refused_not_a_crash(self, ident):
        """The message for a job of another run names its ID, and a list
        nested 100,000 deep cannot be printed."""
        jobs = [{**job(1, "lint", run_id=8), "id": ident},
                job(2, "browser tests")]
        with pytest.raises(rc.ReleaseCheckError, match=(
                "^GitHub's answer for a job has no id$")):
            self.unpassed(jobs)

    def test_two_jobs_with_the_name_of_a_check_are_refused(self):
        """Either could be the one the check counts."""
        jobs = [job(1, "lint"), job(3, "lint", "failure"),
                job(2, "browser tests")]
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"tests.yml run {RUN} attempt {ATTEMPT} has 2 jobs named "
                "lint")):
            self.unpassed(jobs)

    def test_a_check_another_app_must_run_is_refused(self):
        """Only GitHub Actions runs a job. A check another app runs is not
        in the run, so it cannot be judged here."""
        with pytest.raises(rc.ReleaseCheckError, match=(
                "lint must come from GitHub Actions, app 15368, not app 999; "
                "this check reads only Actions jobs")):
            self.unpassed([job(1, "lint")], (("lint", 999),))

    @pytest.mark.parametrize("app", [True, None, "15368"])
    def test_a_check_without_an_app_id_is_refused(self, app):
        """Python counts True as 1."""
        with pytest.raises(rc.ReleaseCheckError, match="lint names no app"):
            self.unpassed([job(1, "lint")], (("lint", app),))

    def test_a_job_github_sent_without_its_fields_is_refused_not_a_crash(
            self):
        """Something that is not a job, or a job without its name, could
        be the job of a required check, so it is refused rather than
        skipped. A job of one without its status cannot be judged."""
        for odd in (None, "lint"):
            with pytest.raises(rc.ReleaseCheckError, match=(
                    "GitHub's answer for a job is not an object")):
                self.unpassed([job(1, "lint"), odd, job(2, "browser tests")])
        for key, sent in (("name", None), ("name", 5), ("run_id", None),
                          ("run_id", True), ("run_attempt", "2")):
            with pytest.raises(rc.ReleaseCheckError, match=(
                    f"GitHub's answer for a job has no {key}")):
                self.unpassed([job(1, "lint"), {**job(3, "x"), key: sent},
                               job(2, "browser tests")])
        no_status = {key: value for key, value in job(1, "lint").items()
                     if key != "status"}
        with pytest.raises(rc.ReleaseCheckError, match=(
                "GitHub's answer for job lint has no status")):
            self.unpassed([no_status, job(2, "browser tests")])


class TestTestsRun:
    PATH = RUNS_PATH

    def page(self, *runs, workflow=TESTS_YML_ANSWER):
        return answers({self.PATH: {"total_count": len(runs),
                                    "workflow_runs": list(runs)},
                        TESTS_YML_PATH: workflow})

    def test_only_tests_yml_push_runs_on_main_at_the_commit_count(self):
        """The query asks GitHub for these; each is checked again here in
        case GitHub ever ignores a filter."""
        fetch = self.page(
            workflow_run(7), workflow_run(8, event="pull_request"),
            workflow_run(9, branch="ci/release"), workflow_run(10, sha="d" * 40),
            workflow_run(11, workflow=TESTS_YML + 1))
        assert rc.tests_run(REPO, SHA, fetch) == workflow_run(7)

    def test_the_highest_run_number_decides_not_the_highest_id(self):
        """GitHub documents run IDs as unique, and run numbers as going up
        with each run of a workflow."""
        fetch = self.page(workflow_run(8, number=1),
                          workflow_run(7, number=2, conclusion="failure"))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"the latest tests.yml push run on main for {SHA} ended "
                "failure, not success")):
            rc.tests_run(REPO, SHA, fetch)
        assert rc.tests_run(REPO, SHA, self.page(
            workflow_run(8, number=1, conclusion="failure"),
            workflow_run(7, number=2)))["id"] == 7

    def test_two_push_runs_with_one_run_number_are_refused(self):
        fetch = self.page(workflow_run(8, number=3), workflow_run(7, number=3))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"two tests.yml push runs on main for {SHA} have the same "
                "run_number, 3")):
            rc.tests_run(REPO, SHA, fetch)

    @pytest.mark.parametrize("total", [0, 1])
    def test_a_count_other_than_the_runs_sent_is_refused(self, total):
        fetch = answers({self.PATH: {"total_count": total,
                                     "workflow_runs": [workflow_run(7),
                                                       workflow_run(8)]},
                         TESTS_YML_PATH: TESTS_YML_ANSWER})
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"GitHub's answer for tests.yml runs counts {total} but "
                "lists 2")):
            rc.tests_run(REPO, SHA, fetch)

    def test_the_latest_push_run_decides(self):
        """A commit pushed to main twice has two runs. A pass in the older
        one says nothing about the newer one, which may have failed or not
        finished."""
        fetch = self.page(workflow_run(8), workflow_run(7, conclusion="failure"))
        assert rc.tests_run(REPO, SHA, fetch)["id"] == 8

    @pytest.mark.parametrize("status", ["queued", "in_progress", "waiting"])
    def test_a_latest_run_that_has_not_finished_is_refused(self, status):
        """A re-run keeps its run's ID and starts a new attempt, whose jobs
        have not all finished while it runs."""
        fetch = self.page(workflow_run(8, status=status, conclusion=None),
                          workflow_run(7))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"the latest tests.yml push run on main for {SHA} is "
                f"{status}, not completed")):
            rc.tests_run(REPO, SHA, fetch)

    @pytest.mark.parametrize("conclusion",
                             ["failure", "cancelled", "startup_failure"])
    def test_a_latest_run_that_did_not_succeed_is_refused(self, conclusion):
        """A cancelled attempt can hold jobs that passed, and a run that
        failed to start has no jobs."""
        fetch = self.page(workflow_run(8, conclusion=conclusion))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"the latest tests.yml push run on main for {SHA} ended "
                f"{conclusion}, not success")):
            rc.tests_run(REPO, SHA, fetch)

    @pytest.mark.parametrize("conclusion", [5, nested(100_000)],
                             ids=["number", "deep"])
    def test_a_latest_run_conclusion_that_is_not_text_is_refused(
            self, conclusion):
        fetch = self.page(workflow_run(8, conclusion=conclusion))
        with pytest.raises(rc.ReleaseCheckError, match=(
                "^GitHub's answer for a tests.yml run has no conclusion$")):
            rc.tests_run(REPO, SHA, fetch)

    @pytest.mark.parametrize("odd", [None, "run", ["run"]])
    def test_something_that_is_not_a_run_is_refused(self, odd):
        """It may be the latest push run, so skipping it could let an older
        pass decide."""
        with pytest.raises(rc.ReleaseCheckError, match=(
                "GitHub's answer for a tests.yml run is not an object")):
            rc.tests_run(REPO, SHA, self.page(odd, workflow_run(7)))

    @pytest.mark.parametrize("key", ["event", "head_sha", "head_branch"])
    @pytest.mark.parametrize("sent", [5, True, "missing"])
    def test_a_run_without_what_the_filter_reads_is_refused(self, key, sent):
        """Without its event, branch or commit, a newer run cannot be told
        apart from the push run on main, which would leave the older pass to
        decide."""
        newer = {**workflow_run(8, conclusion="failure"), key: sent}
        if sent == "missing":
            del newer[key]
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"GitHub's answer for a tests.yml run has no {key}")):
            rc.tests_run(REPO, SHA, self.page(newer, workflow_run(7)))

    def test_a_run_github_sent_with_a_null_event_or_commit_is_refused(self):
        for key in ("event", "head_sha"):
            with pytest.raises(rc.ReleaseCheckError, match=(
                    f"GitHub's answer for a tests.yml run has no {key}")):
                rc.tests_run(REPO, SHA, self.page(
                    {**workflow_run(8), key: None}, workflow_run(7)))

    @pytest.mark.parametrize("branch", [None, "v0.1.0"])
    def test_a_run_on_no_branch_or_a_tag_is_not_a_push_run_on_main(
            self, branch):
        """A run made by a tag's push names the tag as its head_branch, as
        the runs of pypa/build's tags do, and a null one names no branch."""
        fetch = self.page({**workflow_run(8), "head_branch": branch},
                          workflow_run(7))
        assert rc.tests_run(REPO, SHA, fetch)["id"] == 7

    def test_a_push_run_on_main_without_its_fields_is_refused_not_a_crash(
            self):
        """A push run on main without its ID, workflow, run number, attempt
        or status cannot be judged."""
        for key in ("id", "workflow_id", "run_number", "run_attempt",
                    "status"):
            fetch = self.page({**workflow_run(7), key: None})
            with pytest.raises(rc.ReleaseCheckError, match=(
                    f"GitHub's answer for a tests.yml run has no {key}")):
                rc.tests_run(REPO, SHA, fetch)

    @pytest.mark.parametrize("path", [
        f"{REPO}/.github/workflows/tests.yml@main",
        ".github/workflows/tests.yml@",
        ".github/workflows/tests.yml@other.yml",
        "dynamic/tests",
    ])
    def test_the_workflow_id_says_which_runs_are_tests_yml_not_the_path(
            self, path):
        """GitHub sends a run's path in more than one form, and a workflow
        file name may itself hold an @, so the path cannot say which runs
        tests.yml made. The workflow ID can: a newer run of tests.yml
        decides whatever its path, and a run of another workflow does not
        count whatever its path."""
        fetch = self.page(workflow_run(8, path=path, conclusion="failure"),
                          workflow_run(7))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"the latest tests.yml push run on main for {SHA} ended "
                "failure, not success")):
            rc.tests_run(REPO, SHA, fetch)
        assert rc.tests_run(REPO, SHA, self.page(
            workflow_run(8, path=path, workflow=TESTS_YML + 1,
                         conclusion="failure"),
            workflow_run(7)))["id"] == 7

    @pytest.mark.parametrize("workflow", [{}, {"id": None}, {"id": True},
                                          {"id": "434578463"}, None, []])
    def test_an_answer_for_tests_yml_without_its_id_is_refused(self,
                                                               workflow):
        fetch = self.page(workflow_run(7), workflow=workflow)
        with pytest.raises(rc.ReleaseCheckError, match=(
                "GitHub's answer for tests.yml has no id")):
            rc.tests_run(REPO, SHA, fetch)

    def test_a_commit_tests_yml_never_ran_on_main_for_is_refused(self):
        fetch = self.page(workflow_run(8, event="pull_request"))
        with pytest.raises(rc.ReleaseCheckError,
                           match=f"tests.yml has no push run on main for {SHA}"):
            rc.tests_run(REPO, SHA, fetch)

    def test_a_push_run_on_a_second_page_is_read(self):
        others = [workflow_run(100 + i, event="pull_request")
                  for i in range(100)]
        fetch = answers({
            self.PATH: {"total_count": 101, "workflow_runs": others},
            self.PATH.replace("&page=1", "&page=2"): {
                "total_count": 101, "workflow_runs": [workflow_run(7)]},
            TESTS_YML_PATH: TESTS_YML_ANSWER})
        assert rc.tests_run(REPO, SHA, fetch)["id"] == 7

    def test_an_answer_without_its_fields_is_refused_not_a_crash(self):
        fetch = answers({self.PATH: {"total_count": None,
                                     "workflow_runs": [workflow_run(7)]},
                         TESTS_YML_PATH: TESTS_YML_ANSWER})
        with pytest.raises(rc.ReleaseCheckError, match=(
                "GitHub's answer for tests.yml runs has no total_count")):
            rc.tests_run(REPO, SHA, fetch)
        fetch = answers({self.PATH: {"total_count": 1},
                         TESTS_YML_PATH: TESTS_YML_ANSWER})
        with pytest.raises(rc.ReleaseCheckError, match=(
                "GitHub's answer for tests.yml runs has no workflow_runs")):
            rc.tests_run(REPO, SHA, fetch)


class TestGhApi:
    def stand_in(self, tmp_path, monkeypatch, body, status=0):
        """A gh that answers with body, as gh would send a call that names
        no host to GH_HOST, which this sets to another host."""
        gh = tmp_path / "gh"
        (tmp_path / "body").write_text(body)
        gh.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$GH_ARGS"\n'
                      'case "$1 $2 $3" in "api --hostname github.com") ;;\n'
                      '  *) echo "gh: cannot reach $GH_HOST" >&2; exit 1 ;;\n'
                      'esac\n'
                      f"cat '{tmp_path / 'body'}'\n"
                      f'[ {status} -eq 0 ] || echo "gh: Not Found" >&2\n'
                      f"exit {status}\n")
        gh.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
        monkeypatch.setenv("GH_ARGS", str(tmp_path / "args"))
        monkeypatch.setenv("GH_HOST", "ghe.invalid")
        return tmp_path / "args"

    def test_it_gets_the_path_and_parses_the_answer(self, tmp_path,
                                                     monkeypatch):
        args = self.stand_in(tmp_path, monkeypatch, '{"enabled": true}')
        assert rc.gh_api("repos/o/r/thing") == {"enabled": True}
        assert args.read_text().strip() == (
            "api --hostname github.com --method GET repos/o/r/thing")

    def test_a_failed_call_says_what_gh_said(self, tmp_path, monkeypatch):
        self.stand_in(tmp_path, monkeypatch, '{"message": "Not Found"}', 1)
        with pytest.raises(rc.ReleaseCheckError,
                           match="gh api repos/o/r/thing: gh: Not Found"):
            rc.gh_api("repos/o/r/thing")

    def test_an_answer_that_is_not_json_is_refused_not_a_crash(
            self, tmp_path, monkeypatch):
        self.stand_in(tmp_path, monkeypatch, "<html>busy</html>")
        with pytest.raises(rc.ReleaseCheckError, match=(
                "gh api repos/o/r/thing: GitHub's answer is not JSON")):
            rc.gh_api("repos/o/r/thing")

    def test_an_answer_too_deep_for_json_is_refused_not_a_crash(
            self, tmp_path, monkeypatch):
        """json raises RecursionError, not a ValueError, for it."""
        self.stand_in(tmp_path, monkeypatch, TOO_DEEP)
        with pytest.raises(rc.ReleaseCheckError) as refused:
            rc.gh_api("repos/o/r/thing")
        assert str(refused.value) == (
            "gh api repos/o/r/thing: GitHub's answer is not JSON it can "
            f"read: {too_deep_said()}")


def test_rulesets_too_deep_to_compare_are_refused_not_a_crash():
    """matches recurses once per level, so 500 levels on both sides runs
    past Python's recursion limit."""
    with pytest.raises(rc.ReleaseCheckError, match=(
            "^the rulesets are nested too deep to compare$")):
        rc.ruleset_differences({"bypass_actors": nested(500)},
                               {"bypass_actors": nested(500)})


class TestChecksCommand:
    MAIN = str(REPO_ROOT / ".github" / "rulesets" / "protect-main.json")

    def required(self):
        ruleset = json.loads((REPO_ROOT / ".github" / "rulesets" /
                              "protect-main.json").read_text(encoding="utf-8"))
        return [name for name, _ in rc.required_checks(ruleset)]

    def passing(self, run_id=RUN, attempt=ATTEMPT, first=1):
        return [job(first + i, name, run_id=run_id, attempt=attempt)
                for i, name in enumerate(self.required())]

    def serve(self, monkeypatch, jobs, workflow_runs=ON_MAIN, more=None,
              then_runs=None):
        """GitHub's answers: jobs in attempt ATTEMPT of run RUN, the
        tests.yml runs, run RUN asked for again, and any more. When
        then_runs is given, the tests.yml runs are then_runs from the
        second time they are listed on."""
        def listing(runs):
            return {"total_count": len(runs), "workflow_runs": list(runs)}

        fetch = answers({
            jobs_page(): {"total_count": len(jobs), "jobs": jobs},
            TestTestsRun.PATH: listing(workflow_runs),
            RUN_PATH: workflow_run(),
            TESTS_YML_PATH: TESTS_YML_ANSWER, **(more or {})})
        listed = []

        def in_turn(path):
            if path == TestTestsRun.PATH and then_runs is not None:
                listed.append(path)
                if len(listed) > 1:
                    return listing(then_runs)
            return fetch(path)
        monkeypatch.setattr(rc, "gh_api", in_turn)

    def command(self):
        return ["checks", "--repo", REPO, "--sha", SHA, "--ruleset", self.MAIN]

    def test_it_passes_when_main_required_checks_passed(self, monkeypatch,
                                                         capsys):
        self.serve(monkeypatch, self.passing())
        assert rc.main(self.command()) == 0
        assert capsys.readouterr().out == (
            f"release check: the {len(self.required())} checks main "
            f"requires passed on {SHA}\n")

    def test_it_refuses_a_ruleset_file_without_rules_not_a_crash(
            self, monkeypatch, capsys, tmp_path):
        ruleset = tmp_path / "protect-main.json"
        ruleset.write_text(json.dumps({"name": "protect main"}),
                           encoding="utf-8")
        self.serve(monkeypatch, self.passing())
        assert rc.main([*self.command()[:-1], str(ruleset)]) == 1
        assert capsys.readouterr().err == (
            "release check: the ruleset has no list of typed rules\n")

    @pytest.mark.parametrize(("data", "said"), [
        (b"{", ("Expecting property name enclosed in double quotes: line 1 "
                "column 2 (char 1)")),
        (b"\xff{}", ("'utf-8' codec can't decode byte 0xff in position 0: "
                     "invalid start byte")),
        (TOO_DEEP.encode(), too_deep_said())],
        ids=["json", "utf-8", "too-deep"])
    def test_it_refuses_a_ruleset_file_that_is_not_utf_8_json_not_a_crash(
            self, monkeypatch, capsys, tmp_path, data, said):
        ruleset = tmp_path / "protect-main.json"
        ruleset.write_bytes(data)
        self.serve(monkeypatch, self.passing())
        assert rc.main([*self.command()[:-1], str(ruleset)]) == 1
        assert capsys.readouterr().err == (
            f"release check: {ruleset} is not UTF-8 JSON: {said}\n")

    def test_it_stops_the_release_naming_each_check_that_did_not_pass(
            self, monkeypatch, capsys):
        names = self.required()
        jobs = [job(99, names[1], "failure"), *self.passing()[2:]]
        self.serve(monkeypatch, jobs)
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: the checks main requires have not all passed "
            f"on {SHA}: {names[0]}: no job; {names[1]}: failure\n")

    def test_it_stops_the_release_when_tests_yml_never_ran_on_main_for_it(
            self, monkeypatch, capsys):
        """A pull request's run passed every check on this commit, but main
        never ran them on it."""
        self.serve(monkeypatch, self.passing(),
                   [workflow_run(event="pull_request")])
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: tests.yml has no push run on main for {SHA}\n")

    def test_a_re_run_in_progress_stops_the_release(self, monkeypatch,
                                                     capsys):
        """Its latest attempt has not finished."""
        self.serve(monkeypatch, self.passing(),
                   [workflow_run(status="in_progress", conclusion=None)])
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: the latest tests.yml push run on main for {SHA} "
            "is in_progress, not completed\n")

    @pytest.mark.parametrize(("now", "said"), [
        ({"run_attempt": 3, "status": "queued", "conclusion": None},
         "attempt 3, queued, None"),
        ({"run_attempt": 3, "conclusion": "failure"},
         "attempt 3, completed, failure")])
    def test_a_re_run_started_while_the_jobs_were_read_stops_the_release(
            self, monkeypatch, capsys, now, said):
        """The jobs read are the attempt before it, and say nothing of the
        attempt that now decides."""
        self.serve(monkeypatch, self.passing(),
                   more={RUN_PATH: {**workflow_run(), **now}})
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: tests.yml run {RUN} changed while its jobs were "
            f"read: it was attempt {ATTEMPT}, completed, success, and is now "
            f"{said}\n")

    @pytest.mark.parametrize(("newer", "said"), [
        (workflow_run(8, attempt=1, status="in_progress", conclusion=None),
         "is in_progress, not completed"),
        (workflow_run(8, attempt=1, conclusion="failure"),
         "ended failure, not success"),
        (workflow_run(8, attempt=1),
         (f"changed while its jobs were read: it was run {RUN}, number "
          f"{RUN}, attempt {ATTEMPT}, and is now run 8, number 8, "
          "attempt 1"))])
    def test_a_newer_push_run_that_appeared_while_the_jobs_were_read_decides(
            self, monkeypatch, capsys, newer, said):
        """The commit was pushed to main again while run RUN's jobs were
        read. The newer run decides now, and the jobs read say nothing of
        it, even when it passed."""
        self.serve(monkeypatch, self.passing(),
                   then_runs=[workflow_run(), newer])
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: the latest tests.yml push run on main for {SHA} "
            f"{said}\n")

    def test_a_run_github_sent_again_as_something_else_is_refused(
            self, monkeypatch, capsys):
        self.serve(monkeypatch, self.passing(), more={RUN_PATH: []})
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            "release check: GitHub's answer for the tests.yml run is not an "
            "object\n")

    @pytest.mark.parametrize(("now", "said"), [
        ({"run_attempt": str(ATTEMPT)}, "the tests.yml run has no run_attempt"),
        ({"status": None}, "the tests.yml run has no status"),
        ({"conclusion": 1}, "the tests.yml run has no conclusion"),
        ({"id": 8}, f"tests.yml run {RUN} is run 8")])
    def test_a_run_read_again_is_compared_by_its_typed_fields_and_id(
            self, monkeypatch, capsys, now, said):
        """Read as text, attempt "2" is attempt 2, and another run in the
        same state as this one would pass for it."""
        self.serve(monkeypatch, self.passing(),
                   more={RUN_PATH: {**workflow_run(), **now}})
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: GitHub's answer for {said}\n")

    @pytest.mark.parametrize("field", ["id", "run_number", "run_attempt"])
    def test_still_latest_compares_the_runs_as_ints(self, monkeypatch,
                                                     field):
        """True equals 1, so a run whose fields are not read as ints would
        pass for run 1. checks hands it runs tests_run typed, and it holds
        to that on its own."""
        listed = workflow_run(1, attempt=1)
        self.serve(monkeypatch, self.passing(), workflow_runs=[listed])
        with pytest.raises(rc.ReleaseCheckError,
                           match=f"the tests.yml run has no {field}$"):
            rc.still_latest(REPO, SHA, {**listed, field: True}, rc.gh_api)

    def test_a_re_run_of_failed_jobs_that_passed_releases(self, monkeypatch,
                                                          capsys):
        """Attempt 1 failed lint. Re-run failed jobs ran lint again in
        attempt 2 and copied the jobs that had passed into it, with their
        start times. The suite then lists two passing check runs of each
        copied check, started in the same second, and nothing in them says
        which attempt is the later one. Attempt 2's own jobs list each check
        once, and they all passed."""
        names = self.required()
        first = [check_run(100 + i, name, at(i)) for i, name in
                 enumerate(names)]
        first[names.index("lint")]["conclusion"] = "failure"
        copies = [check_run(200 + i, name,
                            at(300) if name == "lint" else at(i))
                  for i, name in enumerate(names)]
        suite = (f"repos/{REPO}/check-suites/{SUITE}/check-runs"
                 "?filter=all&per_page=100&page=1")
        self.serve(monkeypatch, self.passing(first=200), more={suite: {
            "total_count": 2 * len(names), "check_runs": first + copies}})
        assert rc.main(self.command()) == 0
        assert capsys.readouterr().out == (
            f"release check: the {len(names)} checks main requires passed on "
            f"{SHA}\n")

    def test_only_the_latest_attempt_of_the_run_counts(self, monkeypatch,
                                                       capsys):
        """Attempt 1 passed every check. Attempt 2 skipped lint, which
        leaves the run a success, but lint did not pass in it."""
        names = self.required()
        skipped = [job(1 + i, name, "skipped" if name == "lint" else "success")
                   for i, name in enumerate(names)]
        self.serve(monkeypatch, skipped, more={jobs_page(attempt=1): {
            "total_count": len(names),
            "jobs": self.passing(attempt=1, first=100)}})
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: the checks main requires have not all passed "
            f"on {SHA}: lint: skipped\n")

    def test_a_pass_in_an_older_push_run_does_not_count(self, monkeypatch,
                                                         capsys):
        """The same commit was pushed to main twice. The older run passed
        every check; the newer one failed lint and has no job for the rest.
        The newer run decides."""
        names = self.required()
        self.serve(monkeypatch, [job(1, "lint", "failure")],
                   [workflow_run(6, attempt=1), workflow_run()],
                   {jobs_page(6, 1): {"total_count": len(names), "jobs":
                                      self.passing(6, 1, first=100)}})
        assert rc.main(self.command()) == 1
        assert capsys.readouterr().err == (
            f"release check: the checks main requires have not all passed "
            f"on {SHA}: " + "; ".join(
                "lint: failure" if name == "lint" else f"{name}: no job"
                for name in names) + "\n")
