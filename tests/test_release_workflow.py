"""The safety rules of release.yml, pinned so an edit cannot loosen them.

Only a pushed version tag reaches PyPI and GitHub Releases; a manual run
rehearses on TestPyPI. Nothing uploads before the built wheel and sdist have
passed the install smoke test, and every later job takes the build job's own
files by artifact ID. Every job runs on GitHub-hosted runners, never the
self-hosted ones, and only the upload jobs get the OIDC token PyPI trusts.
Each upload stops if the tag no longer names the commit the run built.
"""

import yaml

from tests.paths import REPO_ROOT
from tests.workflow_shell import run_step

WORKFLOW_TEXT = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
    encoding="utf-8")
WORKFLOW = yaml.safe_load(WORKFLOW_TEXT)
JOBS = WORKFLOW["jobs"]

RELEASE = "github.event_name == 'push' && github.ref_type == 'tag'"
REHEARSAL = "github.event_name == 'workflow_dispatch'"
TAG_CHECK = "Check the tag still names this commit"
ID_CHECK = "Check every upload has an artifact ID"
MAIN_CHECKS = "Check main's required checks passed on this commit"
NOTED_CHECK = "Check the rehearsal is of the noted commit"
BUILT = "a" * 40
PUBLISH = "./.github/actions/pypi-publish"
DIGEST = "@sha256:"


def publish_steps(job):
    return [step for step in JOBS[job]["steps"]
            if "pypi-publish" in step.get("uses", "")]


def steps_using(job, action):
    return [step for step in JOBS[job]["steps"]
            if step.get("uses", "").startswith(action + "@")]


def needs(job):
    value = JOBS[job].get("needs", [])
    return [value] if isinstance(value, str) else value


def test_it_runs_on_version_tags_and_by_hand():
    """A tag vX.Y.Z-given-up only marks a version as given up, so it
    starts no run."""
    # PyYAML reads the bare key on: as the boolean True.
    assert sorted(WORKFLOW[True]) == ["push", "workflow_dispatch"]
    assert WORKFLOW[True]["push"] == {"tags": ["v*", "!v*-given-up"]}
    # A run by hand names the commit it rehearses.
    inputs = WORKFLOW[True]["workflow_dispatch"]["inputs"]
    assert list(inputs) == ["sha"]
    assert inputs["sha"]["required"] is True
    assert inputs["sha"]["type"] == "string"


def run_noted_check(noted):
    (step,) = [step for step in JOBS["build"]["steps"]
               if step.get("name") == NOTED_CHECK]
    env = {"PATH": "/usr/bin:/bin", "NOTED": noted, "GITHUB_SHA": BUILT}
    return run_step(step["run"], env)


def test_a_rehearsal_builds_only_the_commit_it_names():
    """A rehearsal stands for the release of the commit written down in
    step 5 of docs/releasing.md, and main may have moved since. So before
    anything else runs, a run by hand stops unless it is of that commit.
    The input reaches the script through env, never into its text, and
    is never printed."""
    first = JOBS["build"]["steps"][0]
    assert first["name"] == NOTED_CHECK
    assert first["if"] == REHEARSAL
    assert first["env"] == {"NOTED": "${{ inputs.sha }}"}
    assert run_noted_check(BUILT).returncode == 0
    for noted in ["b" * 40, BUILT.upper(), BUILT[:7], "", "main",
                  "::notice::injected"]:
        result = run_noted_check(noted)
        assert result.returncode == 1, noted
        assert result.stdout == (
            f"::error::This run is of {BUILT}, not the commit its sha "
            "input names. Note main's commit again as step 5 of "
            "docs/releasing.md says, and rehearse that.\n"), noted


def test_only_a_pushed_tag_reaches_pypi():
    """A manual run started from a tag ref has ref_type tag too, so the
    event name is what keeps it away from PyPI."""
    assert JOBS["pypi"]["if"] == RELEASE
    assert JOBS["github-release"]["if"] == RELEASE
    assert JOBS["testpypi"]["if"] == REHEARSAL


def test_nothing_publishes_before_the_build_is_smoke_tested():
    for job in ("pypi", "testpypi"):
        assert set(needs(job)) == {"build", "smoke"}
    assert set(needs("github-release")) == {"build", "pypi"}


def test_only_the_upload_jobs_get_the_id_token():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for name, job in JOBS.items():
        has_token = job.get("permissions", {}).get("id-token") == "write"
        assert has_token == (name in {"pypi", "testpypi"}), name
    # contents: read lets the tag check read the tag of a private repository.
    assert JOBS["pypi"]["permissions"] == {"id-token": "write",
                                           "contents": "read"}
    assert JOBS["pypi"]["environment"]["name"] == "pypi"
    assert JOBS["testpypi"]["environment"]["name"] == "testpypi"


def test_the_build_stops_unless_mains_required_checks_passed_on_the_tag():
    """Being on main is not enough: an admin can push there past the
    ruleset, and a pull request's checks ran on its own commits. The list of
    checks comes from the tagged commit's copy of the main ruleset."""
    build = JOBS["build"]
    names = [step.get("name") for step in build["steps"]]
    step = build["steps"][names.index(MAIN_CHECKS)]
    assert step["if"] == RELEASE
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert step["run"].split() == [
        "python", "tools/release_check.py", "checks",
        "--repo", '"$GITHUB_REPOSITORY"', "--sha", '"$GITHUB_SHA"',
        "--ruleset", ".github/rulesets/protect-main.json"]
    assert names.index(MAIN_CHECKS) < names.index("Build")
    # actions: read lets it read a private repository's tests.yml runs and
    # their jobs. It reads no check runs, so it has no checks: read.
    assert build["permissions"] == {"contents": "read", "actions": "read"}


def test_the_build_installs_only_hash_locked_tools():
    """--require-hashes refuses any file the lock does not list, and
    --no-isolation builds with the locked setuptools instead of resolving
    setuptools>=77 again in a fresh environment."""
    (step,) = [step for step in JOBS["build"]["steps"]
               if step.get("name") == "Build"]
    assert step["run"].splitlines() == [
        "pip install --require-hashes -r tools/release-requirements.txt",
        "python -m build --no-isolation",
        "python tools/metadata_check.py dist",
    ]


def test_every_job_runs_on_github_hosted_runners():
    """The self-hosted runners keep what a job leaves behind, and once the
    repository is public a pull request can run code on them, so nothing
    that builds, tests or uploads a release runs there."""
    for name, job in JOBS.items():
        if name == "smoke":
            assert job["runs-on"] == "${{ matrix.os }}"
            assert job["strategy"]["matrix"]["os"] == ["ubuntu-latest",
                                                       "macos-latest"]
        else:
            assert job["runs-on"] == "ubuntu-latest", name


def test_each_upload_runs_the_local_action_that_pins_pypas_image():
    for job in ("pypi", "testpypi"):
        assert [step["uses"] for step in publish_steps(job)] == [PUBLISH], job


def local_action(uses):
    with open(REPO_ROOT / uses / "action.yml", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_no_job_with_the_id_token_runs_a_container_named_by_tag():
    """The OIDC token is what PyPI trusts, so every image a job holding it
    runs must be the one that was reviewed. pypa's own action is a composite
    that runs ghcr.io/pypa/gh-action-pypi-publish:<ref>, a tag."""
    for name, job in JOBS.items():
        if job.get("permissions", {}).get("id-token") != "write":
            continue
        assert "container" not in job and "services" not in job, name
        for step in job["steps"]:
            uses = step.get("uses", "")
            assert not uses.startswith("pypa/gh-action-pypi-publish"), name
            if uses.startswith("docker://"):
                assert DIGEST in uses, (name, uses)
            if uses.startswith("./"):
                runs = local_action(uses)["runs"]
                assert runs["using"] == "docker", (name, uses)
                assert runs["image"].startswith("docker://"), (name, uses)
                assert DIGEST in runs["image"], (name, uses)


def test_the_upload_jobs_check_out_only_the_local_action_first():
    """A job sees ./.github/actions only after checkout, and checkout empties
    the workspace, so it comes before the download of dist/. A sparse
    checkout leaves out the rest of the tree, so a dist/ file committed by
    mistake cannot join the build's files in the upload."""
    for job in ("pypi", "testpypi"):
        first = JOBS[job]["steps"][0]
        assert first["uses"].startswith("actions/checkout@"), job
        assert first["with"] == {"persist-credentials": False,
                                 "sparse-checkout": ".github/actions"}, job


def test_no_checkout_leaves_the_token_in_the_workspace():
    for name in JOBS:
        for step in steps_using(name, "actions/checkout"):
            assert step["with"]["persist-credentials"] is False, name


def test_the_rehearsal_skips_attestations_and_targets_testpypi():
    """Attestations are logged publicly and name the repository, so only a
    real release logs one."""
    (step,) = publish_steps("testpypi")
    assert step["with"] == {"repository-url": "https://test.pypi.org/legacy/",
                            "attestations": False}


def test_every_download_is_the_build_jobs_own_artifact():
    """By ID, not by name. Another job in the run could upload a new
    artifact named dist with overwrite, but it could not give it the ID the
    build job's upload got."""
    build = JOBS["build"]
    uploads = steps_using("build", "actions/upload-artifact")
    assert [(step["id"], step["with"]["name"]) for step in uploads] == [
        ("dist", "dist"), ("notes", "notes")]
    for step in uploads:
        assert "overwrite" not in step["with"]
    assert build["outputs"] == {
        "dist-id": "${{ steps.dist.outputs.artifact-id }}",
        "notes-id": "${{ steps.notes.outputs.artifact-id }}",
    }
    wanted = {"smoke": ["dist-id"], "testpypi": ["dist-id"],
              "pypi": ["dist-id"], "github-release": ["dist-id", "notes-id"]}
    for name in JOBS:
        downloads = [step["with"]
                     for step in steps_using(name, "actions/download-artifact")]
        assert [d.get("artifact-ids") for d in downloads] == [
            "${{ needs.build.outputs." + output + " }}"
            for output in wanted.get(name, [])], name
        for download in downloads:
            assert "name" not in download, name
        if downloads:
            assert "build" in needs(name), name


def run_id_check(dist_id, notes_id, event="push", ref_type="tag"):
    (step,) = [step for step in JOBS["build"]["steps"]
               if step.get("name") == ID_CHECK]
    env = {"PATH": "/usr/bin:/bin", "DIST_ID": dist_id, "NOTES_ID": notes_id,
           "GITHUB_EVENT_NAME": event, "GITHUB_REF_TYPE": ref_type}
    return run_step(step["run"], env)


def test_the_build_stops_when_an_upload_has_no_artifact_id():
    """download-artifact reads a blank artifact-ids as no filter and fetches
    every artifact in the run, so build refuses to finish without the IDs."""
    steps = JOBS["build"]["steps"]
    assert steps[-1]["name"] == ID_CHECK
    assert steps[-1]["env"] == {
        "DIST_ID": "${{ steps.dist.outputs.artifact-id }}",
        "NOTES_ID": "${{ steps.notes.outputs.artifact-id }}",
    }
    assert run_id_check("11", "12").returncode == 0
    assert run_id_check("", "12").returncode == 1
    assert run_id_check("11", "").returncode == 1
    # A rehearsal uploads no notes.
    assert run_id_check("11", "", "workflow_dispatch", "branch").returncode == 0
    assert run_id_check("", "", "workflow_dispatch", "branch").returncode == 1


def test_the_sdist_is_smoke_tested_too():
    smokes = [step for step in JOBS["smoke"]["steps"]
              if "install_smoke.sh" in step.get("run", "")]
    assert [step["run"] for step in smokes] == [
        "tools/install_smoke.sh dist/*.whl",
        "tools/install_smoke.sh dist/*.tar.gz",
    ]
    assert "if" not in smokes[0]
    assert smokes[1]["if"] == (
        "matrix.os == 'ubuntu-latest' && matrix.python-version == '3.13'")


def test_the_tag_check_comes_right_before_each_upload():
    for job, upload in (("pypi", PUBLISH),
                        ("github-release", "gh release create")):
        steps = JOBS[job]["steps"]
        names = [step.get("name") for step in steps]
        assert names.count(TAG_CHECK) == 1, job
        check = steps[names.index(TAG_CHECK)]
        after = steps[names.index(TAG_CHECK) + 1]
        assert upload in after.get("uses", "") + after.get("run", ""), job
        assert check["env"] == {"GH_TOKEN": "${{ github.token }}"}, job
