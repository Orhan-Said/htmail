"""The guide's places that say how to go on when the pypi job uploaded
nothing or only some files, or the github-release job failed, pinned whole,
as GitHub shows them.

Found by the judges of 0ec0cfd..0a03612: after a rejected pypi approval
the guide gave the version up without looking at PyPI first, and when
PyPI refused the re-run of a failed pypi job it moved on without the
give-up tag. Found by the judges of 0a03612..a050b0d: the tests of those
fixes only checked that some sentences were in this prose, so a
sentence added beside them that said the opposite, such as giving a
version up while PyPI holds a file of it, still passed.

A published GitHub Release is immutable since 2027-01-02, and GitHub takes
no new release for the tag of one that was deleted. The guide used to have
the reader delete a release or a draft alike and re-run the job, which
would have left the version without a GitHub Release for good.
"""
import pytest

from tests.markdown_prose import elements, left_out, prose, render, walk
from tests.paths import REPO_ROOT

GUIDE = (REPO_ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")

# Setup step 5: the pypi environment, its approval, and a rejected one.
PYPI_ENVIRONMENT = [
    ("`pypi`: under Deployment branches and tags, choose Selected branches "
     "and tags and add the tag rule `v*`. Only a run for a version tag can "
     "then use it. Add yourself under Required reviewers too, so each "
     "release waits in the Actions tab until you approve the `pypi` job. As "
     "the only maintainer you cannot turn on Prevent self-review, so this "
     "adds a pause, not a second person. If you reject "
     "the `pypi` job there, it ends before it starts, and that attempt "
     "uploads nothing, but an earlier attempt of the same run may have. So "
     "look at PyPI first, and go on as The `pypi` job failed below says. "
     "The tag stays, so to release the same commit, re-run the run as that "
     "case says and approve the new attempt. To release another commit "
     "instead, give this version up as The build, the checks or the smoke "
     "test failed below says, but only while PyPI shows no file for the "
     "version, and release the next version. A version with a file on PyPI "
     "is given up only once it is spent, as that case says."),
]

# When a release fails: the pypi job failed, then each state of PyPI.
PYPI_FAILED = [
    ("The `pypi` job failed. PyPI uploads one file at a time, so some files "
     "may already be public. Look at "
     "https://pypi.org/project/htmail/X.Y.Z/#files before you do anything "
     "else. A `pypi` job rejected at its approval, or one whose run was "
     "cancelled before it started, is this case too. That attempt uploaded "
     "nothing, but an earlier attempt of the same run may have, so go by "
     "what PyPI shows, as for any failed `pypi` job. If GitHub offers no "
     "Re-run failed jobs for a rejected or cancelled run, Re-run all jobs "
     "is safe while PyPI has no file of the version."),
    ("If no file is there, fix the cause, such as a missing pending "
     "publisher, and choose Re-run failed jobs. To release another commit "
     "instead, give this version up as The build, the checks or the smoke "
     "test failed says, and release the next version."),
    ("If some files are there, the version is public. Leave the tag where it "
     "is. Choose Re-run failed jobs, never Re-run all jobs. A re-run of the "
     "failed job uploads the same files from the same build. PyPI answers a "
     "file it already has, with the same name and the same bytes, as a "
     "success (`_is_duplicate_file` in Warehouse's "
     "`warehouse/forklift/legacy.py`), so the upload goes on to the files it "
     "is missing. Re-running all jobs builds new files, which PyPI refuses "
     'with "File already exists".'),
    ("Do it within 14 days of the first upload. After that PyPI accepts no "
     "new file for the release. GitHub also lets you re-run a job for 30 "
     "days only, and keeps the build's files as long as the repository's "
     "artifact retention setting says. The setup check requires at least 15 "
     "days, one more than PyPI's 14, because those start at the first "
     "upload, after the build."),
    ("If PyPI refuses the re-run of the failed job anyway, or that re-run "
     "can no longer happen, such as after those days or when GitHub offers "
     "only Re-run all jobs, the version is spent. Give it up as The build, "
     "the checks or the smoke test failed says, so that no later run of it "
     "uploads, and release the next one. This is the only case in which a "
     "version is given up while PyPI holds files of it, and those files "
     "stay public."),
]

# When a release fails: the github-release job failed, then each state of
# the GitHub Release. Only a draft is deleted.
GITHUB_RELEASE_FAILED = [
    ("The `github-release` job failed. The package is already on PyPI, so do "
     "not re-tag. PyPI never accepts a file name twice, even after you "
     "delete the file, so the fix for a broken upload is the next version. "
     "`gh release create` makes a draft, uploads each file to it and "
     "publishes it last. Run `gh release list -R "
     "github.com/Orhan-Said/htmail` and look for `vX.Y.Z`."),
    "If it is not there, re-run only the `github-release` job.",
    ("If it is there as a Draft, delete the draft with `gh release delete -R "
     "github.com/Orhan-Said/htmail vX.Y.Z --yes`, which keeps the tag. Then "
     "re-run only the `github-release` job."),
    ("If it is there and not a draft, it was published with every file, so "
     "there is nothing to re-run. Never delete it: a published release is "
     "immutable, and GitHub takes no new release for the tag of one that was "
     "deleted."),
]


def shown_item(start, text=GUIDE):
    """The one list item of text whose prose starts with start, as GitHub
    shows it: its prose, then the prose of each item of the lists in it.
    Anything else in it, or in those items, fails."""
    (found,) = [element for element in walk(render(text))
                if element.tag == "li" and prose(element).startswith(start)]
    shown = [prose(found)]
    for block in left_out(found):
        assert block.tag == "ul", block.tag
        for child in elements(block):
            assert left_out(child) == [], prose(child)
            shown.append(prose(child))
    return shown


def test_the_pypi_environment_says_how_to_go_on_after_a_rejection():
    assert shown_item("`pypi`: under") == PYPI_ENVIRONMENT


def test_a_failed_pypi_job_says_what_to_do_for_each_state_of_pypi():
    assert shown_item("The `pypi` job failed.") == PYPI_FAILED


def test_a_failed_github_release_job_deletes_only_a_draft():
    assert shown_item("The `github-release` job failed.") == (
        GITHUB_RELEASE_FAILED)


@pytest.mark.parametrize("start, anchor, added", [
    ("`pypi`: under", "As the only maintainer",
     ("Even if PyPI lists a file from an earlier attempt, mark the version "
      "given up and release another commit.")),
    ("The `pypi` job failed.", "may already be public.",
     ("Even if PyPI lists a file from an earlier attempt, mark the version "
      "given up and release another commit.")),
    ("The `github-release` job failed.", "there is nothing to re-run.",
     "Or delete it, and re-run the job."),
])
def test_a_sentence_added_to_a_pinned_place_fails(start, anchor, added):
    """The contradiction the judges added, which the earlier tests let
    through, added to each place."""
    assert GUIDE.count(anchor) == 1, anchor
    changed = GUIDE.replace(anchor, f"{anchor} {added}")
    assert shown_item(start, changed) != shown_item(start)
