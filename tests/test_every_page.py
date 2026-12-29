"""How the release check reads a list GitHub hands out in pages.

_every_page reads every page of a list such as tests.yml's runs or an
attempt's jobs, and refuses one that changed while it was read. These
tests hand it GitHub's answers through a fetch that answers from a dict.
"""
import json

import pytest

from tests.github_answers import (
    ATTEMPT,
    REPO,
    RUN,
    RUNS_PATH,
    SHA,
    TESTS_YML_ANSWER,
    TESTS_YML_PATH,
    answers,
    job,
    jobs_page,
    rc,
    workflow_run,
)
from tests.paths import REPO_ROOT


class TestAttemptJobs:
    WHAT = f"GitHub's answer for tests.yml run {RUN} attempt {ATTEMPT}"

    def pages(self, *pages, attempt=ATTEMPT):
        """GitHub's answers: each page a (total_count, jobs) pair."""
        return answers({jobs_page(attempt=attempt, number=number): {
            "total_count": total, "jobs": jobs}
            for number, (total, jobs) in enumerate(pages, 1)})

    def read(self, fetch, attempt=ATTEMPT):
        return rc.attempt_jobs(REPO, workflow_run(attempt=attempt), fetch)

    def test_every_job_of_the_run_s_latest_attempt_is_read(self):
        """The run names its latest attempt; the jobs come from it."""
        fetch = self.pages((2, [job(1, "a", attempt=3), job(2, "b",
                                                            attempt=3)]),
                           attempt=3)
        assert self.read(fetch, attempt=3) == [job(1, "a", attempt=3),
                                               job(2, "b", attempt=3)]

    def test_every_page_is_read(self):
        first = [job(i, f"check {i}") for i in range(100)]
        fetch = self.pages((101, first), (101, [job(100, "last")]))
        assert self.read(fetch) == [*first, job(100, "last")]

    @pytest.mark.parametrize("total", [0, 1, -1])
    def test_a_count_other_than_the_jobs_sent_is_refused(self, total):
        """A count of 0 next to two jobs, or below them, says the answer is
        not what it seems."""
        fetch = self.pages((total, [job(1, "a"), job(2, "b")]))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} counts {total} but lists 2")):
            self.read(fetch)

    def test_a_page_that_ends_before_the_count_is_refused(self):
        fetch = self.pages((3, [job(1, "a"), job(2, "b")]), (3, []))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} counts 3 but lists 2")):
            self.read(fetch)

    def test_a_count_that_changes_between_pages_is_refused(self):
        """A job added while the pages were read can shift a job from one
        page to the next, past this check."""
        first = [job(i, f"check {i}") for i in range(100)]
        fetch = self.pages((101, first), (102, [job(100, "a"), job(101, "b")]))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} changed its count from 101 to 102 while it "
                "was read")):
            self.read(fetch)

    def test_a_job_listed_twice_is_refused(self):
        """A job added at the front while one job is removed keeps the
        count, and shifts the last job of page 1 onto page 2. It is then
        read twice, and the new job not at all."""
        first = [job(i, f"check {i}") for i in range(100)]
        fetch = self.pages((101, first), (101, [job(99, "check 99")]))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} lists ID 99 twice")):
            self.read(fetch)

    def test_a_short_page_before_the_count_is_reached_is_refused(self):
        """Only the last page may hold fewer than 100 jobs. One before it
        that does lost jobs, even when a later page makes up the count."""
        fetch = self.pages((201, [job(i, "a") for i in range(100)]),
                           (201, [job(i, "b") for i in range(100, 150)]),
                           (201, [job(i, "c") for i in range(150, 201)]))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} counts 201 but lists 150")):
            self.read(fetch)

    def test_a_list_longer_than_the_check_reads_is_refused_unread(self):
        """The check reads at most 10 pages of a list. GitHub lists at most
        1000 results of a filtered query such as the runs, and an attempt
        has far fewer jobs, so a longer list is refused before a second
        page is read."""
        fetch = self.pages((1001, [job(i, "a") for i in range(100)]))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} counts 1001, more than the 1000 this check "
                "reads")):
            self.read(fetch)

    @pytest.mark.parametrize(("odd", "said"), [
        (None, "is not an object"), ({"name": "a"}, "has no id"),
        ({"id": True, "name": "a"}, "has no id")])
    def test_a_job_without_its_id_is_refused(self, odd, said):
        """Without its ID, a job read twice cannot be told apart."""
        fetch = self.pages((2, [job(1, "a"), odd]))
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"GitHub's answer for a job {said}")):
            self.read(fetch)

    def test_an_answer_without_its_fields_is_refused_not_a_crash(self):
        fetch = answers({jobs_page(): {"jobs": [job(1, "a")]}})
        with pytest.raises(rc.ReleaseCheckError, match=(
                f"{self.WHAT} has no total_count")):
            self.read(fetch)


class TestTestsRunPages:
    PATH = RUNS_PATH

    def page(self, *runs, workflow=TESTS_YML_ANSWER):
        return answers({self.PATH: {"total_count": len(runs),
                                    "workflow_runs": list(runs)},
                        TESTS_YML_PATH: workflow})

    def paged(self, first, then, rest):
        """GitHub's answers for 101 runs over two pages: page 1 lists the
        runs first the first time it is read and then from then on, and
        page 2 lists rest. Returns the fetch and the paths it was asked."""
        asked = []

        def fetch(path):
            asked.append(path)
            if path == self.PATH:
                runs = first if asked.count(path) == 1 else then
                return {"total_count": 101, "workflow_runs": runs}
            return {f"{self.PATH[:-1]}2": {"total_count": 101,
                                            "workflow_runs": rest},
                    TESTS_YML_PATH: TESTS_YML_ANSWER}[path]
        return fetch, asked

    def test_a_run_added_while_a_later_page_was_read_is_refused(self):
        """A newer run, which failed, is added at the front of the list
        once page 1 was read, and a run on page 1 is deleted, so the count
        stays and page 2 is what it was. Read alone, the pages show only
        the older run, which passed. Page 1 is read again, and has
        changed."""
        before = [workflow_run(number) for number in range(101, 1, -1)]
        after = [workflow_run(102, conclusion="failure"),
                 *[run for run in before if run["id"] != 50]]
        fetch, _ = self.paged(before, after, [workflow_run(1)])
        with pytest.raises(rc.ReleaseCheckError, match=(
                "GitHub's answer for tests.yml runs changed while it was "
                "read: its first page, read again, is not what it was")):
            rc.tests_run(REPO, SHA, fetch)

    def test_a_count_that_changed_by_the_second_read_is_refused(self):
        """A run deleted from page 2 once it was read keeps page 1 as it
        was, and leaves the listing short of the runs it says it has."""
        before = [workflow_run(number) for number in range(101, 1, -1)]
        fetch, asked = self.paged(before, before, [workflow_run(1)])

        def shrunk(path):
            answer = fetch(path)
            if path == self.PATH and asked.count(path) > 1:
                return {**answer, "total_count": 100}
            return answer
        with pytest.raises(rc.ReleaseCheckError, match=(
                "its first page, read again, is not what it was")):
            rc.tests_run(REPO, SHA, shrunk)

    def test_a_first_page_whose_runs_only_moved_on_is_no_change(self):
        """A run on page 1 that finished while page 2 was read is the same
        run, so page 1 is read twice and the listing stands."""
        before = [workflow_run(number) for number in range(101, 1, -1)]
        running = [{**run, "status": "in_progress", "conclusion": None}
                   if run["id"] == 60 else run for run in before]
        fetch, asked = self.paged(running, before, [workflow_run(1)])
        assert rc.tests_run(REPO, SHA, fetch)["id"] == 101
        assert asked.count(self.PATH) == 2

    def test_a_list_on_one_page_is_read_once(self):
        fetch = self.page(workflow_run(7))
        asked = []

        def counted(path):
            asked.append(path)
            return fetch(path)
        rc.tests_run(REPO, SHA, counted)
        assert asked.count(self.PATH) == 1


def test_a_re_run_seen_when_page_1_is_read_again_decides(monkeypatch,
                                                          capsys):
    """101 push runs of the commit list over two pages. The latest, run
    101, is on page 1 in attempt 2, which passed. A re-run starts it again
    as attempt 3 just before the check reads page 1 for the last time. The
    run keeps its ID, so the listing stands, and its attempt as read last
    decides: it has not finished."""
    main = REPO_ROOT / ".github" / "rulesets" / "protect-main.json"
    names = [name for name, _ in rc.required_checks(
        json.loads(main.read_text(encoding="utf-8")))]
    runs = [workflow_run(number) for number in range(101, 0, -1)]
    re_run = {**runs[0], "run_attempt": 3, "status": "in_progress",
              "conclusion": None}
    reads = []

    def fetch(path):
        if path == RUNS_PATH:
            reads.append(path)
            first = [re_run, *runs[1:100]] if len(reads) == 4 else runs[:100]
            return {"total_count": 101, "workflow_runs": first}
        return {f"{RUNS_PATH[:-1]}2": {"total_count": 101,
                                       "workflow_runs": runs[100:]},
                TESTS_YML_PATH: TESTS_YML_ANSWER,
                jobs_page(101): {"total_count": len(names), "jobs": [
                    job(index, name, run_id=101)
                    for index, name in enumerate(names, 1)]},
                f"repos/{REPO}/actions/runs/101": runs[0]}[path]
    monkeypatch.setattr(rc, "gh_api", fetch)
    assert rc.main(["checks", "--repo", REPO, "--sha", SHA, "--ruleset",
                    str(main)]) == 1
    assert capsys.readouterr().err == (
        f"release check: the latest tests.yml push run on main for {SHA} is "
        "in_progress, not completed\n")
    assert len(reads) == 4
