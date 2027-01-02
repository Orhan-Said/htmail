# Releasing htmail

A release is a new tag on GitHub. A new `vX.Y.Z` tag runs
`.github/workflows/release.yml` when GitHub Actions and the workflow are on,
the tagged commit has the workflow, and its message does not ask to skip
workflows. The workflow builds the package once, installs that wheel fresh on
Linux and macOS and the sdist on Linux, smoke-tests them, waits for your
approval, uploads them to PyPI, and then creates the GitHub Release with the
changelog section as its notes. No PyPI token is stored anywhere. PyPI trusts
the workflow itself, through trusted publishing.

## One-time setup

Do these in order. The tag rulesets go in first, so `v*` tags are
protected before the repository is public. That order needs GitHub Pro or
higher, which enforces rulesets on a private repository; this account has
Pro. On GitHub Free a ruleset applies only to a public repository, so
after step 1, make the repository public (step 3) before step 2, and do
step 2 straight after, before any tag is made. A rehearsal publishes the full
source on TestPyPI, and on GitHub Free a private repository cannot have
environment rules, so the repository goes public before the environments
are made. The rulesets and the environments come before the pending
publishers, so no publisher exists before its protections do. The last step
checks the result.

1. **Remove the self-hosted runners from this repository.** A pull request
   from a fork runs the fork's own copy of the workflows, so it can ask for a
   self-hosted runner by name, whatever `tests.yml` says, and approving the
   run does not change what it runs. The Mac Studio runners keep what a job
   leaves behind. Before the repository goes public, remove them under
   *Settings*, *Actions*, *Runners*, and delete the `LINUX_RUNNER` and
   `MACOS_RUNNER` variables. Every job then runs on GitHub-hosted runners,
   which are free for public repositories.

2. **Protect `main` and the release tags.** The run a new tag starts
   uses the copy of `release.yml` at the tagged commit, and that copy can
   leave out every check the workflow makes. So who can make a `v*` tag
   decides who can publish. Under *Settings*, *Rules*, *Rulesets*, choose
   *New ruleset*, then *Import a ruleset*, and import both of these files:

   - `.github/rulesets/release-tags-create.json` (*release tags: admins
     create*): only a repository admin can create a `v*` tag.
   - `.github/rulesets/release-tags-freeze.json` (*release tags: never
     move*): while it is active, no one can move or delete a `v*` tag,
     admins included.

   `.github/rulesets/protect-main.json` (*protect main*) is already active
   here. It makes `main` take changes only through a pull request, and it
   names the checks a release waits for. Importing it again would make a
   second ruleset with the same name, so update the live one from the file,
   now and whenever the file changes:

   ```bash
   id=$(gh api --hostname github.com repos/Orhan-Said/htmail/rulesets --jq '.[] | select(.name == "protect main") | .id')
   gh api --hostname github.com --method PUT "repos/Orhan-Said/htmail/rulesets/$id" --input .github/rulesets/protect-main.json
   ```

   Each `gh` command in this guide names github.com, and the repository
   when it takes one. Without them gh sends a call to the host in
   `GH_HOST`, or to the only one it has a login for, and takes the
   repository from `GH_REPO` or the checkout's remotes.

   An admin can still push to `main` past *protect main*, so the release
   also confirms that the required checks passed on the tagged commit
   itself. Check that all three rulesets show as *Active*. Then run the
   setup check from step 8. It reports the steps still to come. If it also
   reports a ruleset as different from its file, GitHub stored that ruleset
   differently from the file. Find out how before going on: a parameter
   GitHub changed or added can weaken a rule.

3. **Make the repository public.** The PyPI page shows the README, whose
   images and links point at GitHub, and the PyPI upload carries attestations
   that name the repository. Then turn on three protections:

   - *Release immutability*: once a GitHub Release is published, no one can
     change its files, or move or delete its tag while the release exists.
     It covers only the releases published after you turn it on.
   - *Secret scanning*: GitHub alerts you when it finds a key or a token in
     the repository's history.
   - *Dependabot alerts*: GitHub alerts you when a dependency has a known
     vulnerability, the release tools in `tools/release-requirements.txt`
     included.

   ```bash
   gh api --hostname github.com --method PUT repos/Orhan-Said/htmail/immutable-releases
   gh api --hostname github.com --method PATCH repos/Orhan-Said/htmail -f 'security_and_analysis[secret_scanning][status]=enabled' --jq .security_and_analysis.secret_scanning.status
   gh api --hostname github.com --method PUT repos/Orhan-Said/htmail/vulnerability-alerts
   ```

   Turn on private vulnerability reporting too. The *Report a vulnerability*
   button that `SECURITY.md` sends reporters to depends on it, and GitHub
   offers it only on a public repository:

   ```bash
   gh api --hostname github.com --method PUT repos/Orhan-Said/htmail/private-vulnerability-reporting
   ```

4. **Require the Windows check.** GitHub billing blocks Windows runners
   while the repository is private, so `tests.yml` skips the
   `windows locking` job until it is public, and *protect main* leaves it
   out. A release does not wait for it until then. A public repository runs
   it for free. Once it passes on a pull request, add
   `{ "context": "windows locking", "integration_id": 15368 }` to the
   required checks in `.github/rulesets/protect-main.json`, with the matching
   change to `tests/test_rulesets.py`, in a pull request. In the same pull
   request, delete the windows job's `if:` line from `tests.yml`, and change
   the test in `tests/test_tests_workflow.py` that expects it. A job its
   `if:` skips reports success to a required check, so the line would let a
   pull request merge without the Windows tests should the repository ever
   be private again. Merge it, then update the live ruleset with the `PUT`
   command from step 2.

5. **GitHub environments.** In the repository settings, under
   *Environments*, create both:

   - `pypi`: under *Deployment branches and tags*, choose *Selected branches
     and tags* and add the tag rule `v*`. Only a run for a version tag can
     then use it. Add yourself under *Required reviewers* too, so each
     release waits in the *Actions* tab until you approve the `pypi` job.
     As the only maintainer you cannot turn on *Prevent self-review*, so
     this adds a pause, not a second person. If you reject the `pypi` job
     there, it ends before it starts, and that attempt uploads nothing,
     but an earlier attempt of the same run may have. So look at
     PyPI first, and go on as *The `pypi` job failed* below says. The tag
     stays, so to release the same commit, re-run the run as that case says
     and approve the new attempt. To release another commit instead, give
     this version up as *The build, the checks or the smoke test failed*
     below says, but only while PyPI shows no file for the version, and
     release the next version. A version with a file on PyPI is given up only
     once it is spent, as that case says.
   - `testpypi`: add the branch rule `main`, not `v*`, because a rehearsal
     runs from `main`.

   A job that names a missing environment makes GitHub create it with no
   rules at all, and a pending publisher would accept uploads from it,
   because PyPI checks only the environment's name. The setup check in step
   8 confirms that both environments still have their rules.

6. **PyPI.** Sign in to pypi.org, open *Your account*, then *Publishing*
   (https://pypi.org/manage/account/publishing/), and add a pending publisher
   for GitHub with these fields:

   | Field | Value |
   |-------|-------|
   | PyPI project name | `htmail` |
   | Owner | `Orhan-Said` |
   | Repository name | `htmail` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

   PyPI can refuse a name it has reserved, and that only shows at this step.
   If it does, the distribution name has to change in `pyproject.toml`; the
   import name and the commands stay the same.

   A pending publisher does not reserve the name. Until the first upload
   creates the project, anyone can register `htmail`, and the pending
   publisher then stops working. Make the first tag soon after this step.

7. **TestPyPI.** Do the same on test.pypi.org, with the environment name
   `testpypi`. It is a separate site with its own account.

8. **Check the setup.** From a checkout of `main`, with gh signed in as the
   repository admin, run:

   ```bash
   python3.12 tools/setup_check.py --repo Orhan-Said/htmail
   ```

   It asks GitHub whether the repository is public, its default branch is
   `main`, GitHub Actions is on and allows all actions, or selected ones
   with the GitHub-owned ones allowed and none blocked by a pattern that
   starts with `!`, `release.yml` and `tests.yml` are enabled, workflow
   artifacts are kept for at least 15 days, the self-hosted runners and their
   variables are gone, each environment takes runs only from its rule, each
   ruleset has its file's target, enforcement, conditions, bypass list and
   rules, *protect main* requires `windows locking`, the `pypi` environment
   has a required reviewer, and private vulnerability reporting, release
   immutability, secret scanning and Dependabot alerts are on. The check
   matches no patterns, so it also reports selected actions that leave the
   GitHub-owned ones out, even with a pattern for each action the workflows
   use. A file with any other field besides its name is reported, as a field
   the check does not compare. It prints every difference it finds, or one
   line saying the repository is set up. It changes nothing, and it does not
   say whether an alert is open: those are in the repository's *Security*
   tab.

## Rehearse on TestPyPI

```bash
gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref main -f sha=SHA
```

Put the full SHA of the commit you mean to rehearse in place of `SHA`:
before a release, the one you wrote down in step 5 of *Each release*. The
run builds the commit `main` names when it starts, and stops before it
builds anything unless that is the commit `sha` names, so a merge since
you wrote it down fails the run instead of rehearsing another commit.

A manual run builds the package with its version stamped `X.Y.Z.devN`, where
N is the run number, because TestPyPI, like PyPI, never accepts the same
version twice. It runs the same smoke test, uploads to TestPyPI, and stops
there. It never touches PyPI or GitHub Releases. GitHub only offers a manual
run once the workflow file is on `main`.

The upload includes the sdist, which is the full source, and anyone can
download it from TestPyPI. Rehearse only once the repository is public.

To retry a failed rehearsal, run the same command again instead of
re-running the old run. A new run gets a new run number, so it builds a
version TestPyPI has never seen, and it does not depend on what the failed
attempt uploaded.

To try the rehearsal build, download htmail alone from TestPyPI, then install
that file, so its dependencies come from PyPI:

```bash
python3.12 -m pip download --no-deps --only-binary :all: --index-url https://test.pypi.org/simple/ --dest rehearsal htmail==X.Y.Z.devN
pipx install --python python3.12 ./rehearsal/htmail-X.Y.Z.devN-py3-none-any.whl
```

htmail needs Python 3.11 or newer, and the `python3` that macOS ships is
3.9, so the commands name `python3.12`. Any 3.11 or newer works.

Anyone can upload to TestPyPI. A command that looks for dependencies there,
such as one with `--extra-index-url`, can install a `flask` that someone
else uploaded and run their code on your machine.

## Each release

1. On a branch, set `VERSION` in `htmail/config.py` to the new version. It is
   the only place the version is written.
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD`,
   add a new empty `## [Unreleased]` above it, and update the link
   references at the bottom:

   ```markdown
   [Unreleased]: https://github.com/Orhan-Said/htmail/compare/vX.Y.Z...HEAD
   [X.Y.Z]: https://github.com/Orhan-Said/htmail/releases/tag/vX.Y.Z
   ```

3. For the first release only, also edit `SECURITY.md`. Under *Supported
   versions* it says there are no tagged releases and to install from
   `main`. Replace that with which releases get fixes, for example: "Fixes
   go into the latest release. Upgrade with `pipx upgrade htmail`."
4. Open a pull request and merge it once the checks pass. The presets that
   ship with the app show pictures from the website, so if they show new
   ones, publish those with the website first, as
   [Publishing the default feed](feed.md#publishing-the-default-feed) says.
   Then check that every picture is online:

   ```bash
   python3.12 tools/check_pictures.py htmail/presets
   ```

   The run checks this too, in a rehearsal and in a release, and stops
   before it builds if one is missing.
5. Look up the commit the merge made on `main`, with the pull request's
   number in place of `PR`:

   ```bash
   gh pr view -R github.com/Orhan-Said/htmail PR --json state,baseRefName,mergeCommit
   ```

   Once it shows the state `MERGED` and the base `main`, write down its
   `mergeCommit` `oid`, the full SHA of the commit the merge made. You
   rehearse and tag that commit and no other. Then wait for the `tests` run
   on `main` for that commit to pass. The pull request's checks ran on the
   pull request's own commits, and the release refuses a tag unless every
   one of the required checks in *protect main* passed on the tagged commit
   itself, in the `tests` run on `main` for that commit. Look it up with its
   SHA in place of `SHA`:

   ```bash
   gh run list -R github.com/Orhan-Said/htmail --workflow tests.yml --branch main --event push --commit SHA --limit 1 --json headSha,status,conclusion
   ```

   It lists nothing until that run starts. Once it shows `completed` and
   `success`, run the setup check from step 8 of the setup again.
6. For the first release, and whenever `release.yml`, `.github/actions` or
   `tools/release-requirements.txt` changed since the last one, rehearse
   the commit you wrote down, as *Rehearse on TestPyPI* says, and install
   the rehearsal wheel. Then look up the latest rehearsal of that commit,
   with its SHA in place of `SHA`:

   ```bash
   gh run list -R github.com/Orhan-Said/htmail --workflow release.yml --event workflow_dispatch --commit SHA --limit 1 --json headSha,status,conclusion
   ```

   Tag only once it shows `completed` and `success`. Once a tag is made, a
   failed upload can leave its version half published.
7. Tag the commit you wrote down: put its SHA in place of `SHA` below.
   The commands look up the commit `main` names on GitHub, and `test`
   checks that you put a SHA in and that `main` still names it. If the
   lookup fails, they stop there. If anything was merged after the commit
   you wrote down, they print nothing and tag nothing: see what was merged
   and start again from step 5. Otherwise they make an annotated tag
   object for that commit, then the tag itself, `refs/tags/vX.Y.Z`, and
   print the new tag. They check `main` only once, before the two writes,
   so a merge between that check and the tag does not stop it. The tag
   then still names the commit you wrote down and rehearsed. They go to
   github.com through gh and use no git remote, so no `origin`, upstream
   or `insteadOf` setting decides which commit is tagged or where the tag
   goes. The tag rulesets let only a repository admin make a `v*` tag.

   ```bash
   sha=SHA
   main=$(gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/heads/main --jq .object.sha) &&
     test -n "$sha" && test "$main" = "$sha" &&
     tag=$(gh api --hostname github.com --method POST repos/Orhan-Said/htmail/git/tags -f tag=vX.Y.Z -f message="htmail X.Y.Z" -f object="$sha" -f type=commit --jq .sha) &&
     gh api --hostname github.com --method POST repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/vX.Y.Z -f sha="$tag"
   ```

   If they print an error after the lookup, or you cannot tell whether
   they finished, such as when the connection dropped, look the tag up
   before anything else:

   ```bash
   gh api --hostname github.com repos/Orhan-Said/htmail/commits/refs/tags/vX.Y.Z --jq .sha
   ```

   - If it prints the SHA you wrote down, the tag is made: look for its run
     in Actions.
   - If it fails with `No commit found for SHA: refs/tags/vX.Y.Z (HTTP 422)`,
     there may be no tag, or a tag that names something other than a
     commit. Look up the tag's ref, below, before you do anything else.
   - If it answers anything else, another SHA or another error, do not run
     step 7 again, and do not move or delete the tag. Look it up again once
     GitHub answers, and if it names another commit, find out how before
     you release anything.

   The tag's ref:

   ```bash
   gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/tags/vX.Y.Z --jq '.ref + " " + .object.type + " " + .object.sha'
   ```

   - If it fails with `Not Found (HTTP 404)`, or prints `refs/tags/vX.Y.Z`
     followed by tag, tree or blob and a SHA, write its answer down, and
     look the tag's commit up once more, below, before you do anything
     else.
   - If it answers anything else, do not run step 7 again. Look the tag up
     again once GitHub answers.

   The tag's commit, once more. GitHub also answers `Not Found (HTTP 404)`
   for a repository it will not show, and a step 7 that had not finished
   may have made the tag since the first lookup:

   ```bash
   gh api --hostname github.com repos/Orhan-Said/htmail/commits/refs/tags/vX.Y.Z --jq .sha
   ```

   - If it prints the SHA you wrote down, the tag is made: look for its run
     in Actions.
   - If it fails with `No commit found for SHA: refs/tags/vX.Y.Z (HTTP 422)`
     again, look the tag's ref up once more, below, before you do anything
     else.
   - If it answers anything else, do not run step 7 again, and do not move
     or delete the tag. Start again from the first lookup once GitHub
     answers.

   The tag's ref, once more. That error does not tell a tag that names
   something other than a commit from no tag, and since the first ref
   lookup the tag may have been made or deleted, or come to name something
   else:

   ```bash
   gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/tags/vX.Y.Z --jq '.ref + " " + .object.type + " " + .object.sha'
   ```

   - If it fails with `Not Found (HTTP 404)`, as the first ref lookup did,
     there is no tag: run step 7 again. A tag object an earlier attempt
     made stays unused and does no harm.
   - If it prints the same line as the first ref lookup did, down to the
     SHA, and the line ends with tree or blob and a SHA, the tag names
     something other than a commit. Leave it as it is, find out how it was
     made, and release the next version.
   - If it prints the same line as the first ref lookup did, down to the
     SHA, and the line ends with tag and a SHA, look up what that tag
     object names, below, before you do anything else.
   - If it answers anything else, or not as the first ref lookup did, do
     not run step 7 again, and do not move or delete the tag. Start again
     from the first lookup once GitHub answers.

   What the tag object names. Each tag step 7 makes is annotated, so its
   ref names a tag object, and only that object says which commit the tag
   names. Put the SHA the ref's line ends with in place of `OBJECT`:

   ```bash
   gh api --hostname github.com repos/Orhan-Said/htmail/git/tags/OBJECT --jq '.sha + " " + .object.type + " " + .object.sha'
   ```

   - If it prints the SHA you put in, then tree or blob and a SHA, the tag
     names something other than a commit. Leave it as it is, find out how
     it was made, and release the next version.
   - If it prints the SHA you put in, then tag and a SHA, that object names
     another tag object. Look that one up the same way, with its SHA in
     place of `OBJECT`, and so on through each tag object named in turn,
     until one names a tree, a blob or a commit. Then do as the bullet for
     that answer says. The workflow looks up at most five tag objects, so
     while GitHub's commit lookup finds no commit for the tag, its run
     fails the tag check and asks for a re-run. If a lookup names a tag
     object you have looked up already, do not run step 7 again, and do
     not move or delete the tag. Start again from the first lookup once
     GitHub answers.
   - If it prints the SHA you put in, then commit and a SHA, the tag names
     that commit, though the commit lookups found none. Do not run step 7
     again, and do not move or delete the tag. Start again from the first
     lookup later.
   - If it answers anything else, do not run step 7 again, and do not move
     or delete the tag. Start again from the first lookup once GitHub
     answers.

The workflow refuses the release, before anything is uploaded, when the
tagged commit is not on `main`, the latest `tests` run on `main` for that
commit has not finished with success, a check that *protect main* requires
did not pass in that run, the tag is not `v` plus the version in the built
wheel, or the changelog has no dated section for that version.

Once the build and the smoke test pass, the `pypi` job waits for you, and
nothing is on PyPI until you approve it. Open the run in the *Actions* tab,
check that it is for the tag you made and the commit you wrote down, then
choose *Review deployments*, `pypi` and *Approve and deploy*. If a run you
did not start asks for approval, reject it, and find out who made its tag
before you release anything.

Just before the PyPI upload, and again before the GitHub Release, the
workflow checks that the tag still names the commit the run built. Before
that check, the PyPI job also checks that the version is not given up:
that the run's own tag plus
-given-up, such as `vX.Y.Z-given-up` for `vX.Y.Z`, is not tagged, and that
no later version is tagged.

## When a release fails

- **The build, the checks or the smoke test failed.** Nothing is public yet.
  - If the only failed step is *Check main's required checks passed on this
    commit*, because main's checks had not finished, wait until they pass
    and choose *Re-run failed jobs*. The tag still names the same commit,
    so the re-run builds that commit again.
  - If the only failed step is *Check the presets' pictures are online*,
    publish the pictures it names with the website, and then choose *Re-run
    failed jobs* in the same way. If a preset names the wrong picture, the
    commit itself has to change: give the version up, as below.
  - Otherwise give the version up before you fix anything. If a run for it is
    still running or waiting for approval, cancel it, and wait until Actions
    shows it as finished. Then tag the commit you wrote down in step 5 with
    the version's own tag plus -given-up, letter for letter: put the
    version's tag in place of `vX.Y.Z` on the first line below and the
    commit's SHA in place of `SHA` on the second. The command takes the tag
    from that one line for its lookups and the give-up tag. For a release
    candidate tagged `v2.0.0rc1`, that makes `v2.0.0rc1-given-up`, and
    `v2.0.0-given-up` would not stop its runs. From then on no run for this
    version uploads to PyPI, a re-run included, and the new tag starts no run
    of its own. The command first looks up the version's tag, and goes on
    only if GitHub answers with that very tag, since gh cuts a name at a # or
    a question mark and would look up a shorter one. It then looks up the
    commit the tag names, and makes the give-up tag only if that is the
    commit you put in. If it prints nothing, or fails with `Not Found (HTTP
    404)` or `No commit found for SHA: refs/tags/vX.Y.Z (HTTP 422)`, it made
    nothing, and running it again changes nothing: check the tag and the SHA
    you put in. If both are right, there is no such tag, the tag names
    another commit or something other than a commit, or its name holds a # or
    a question mark, which the command cannot give up. Do not run step 7 or
    make any other tag for this version, not even when there is no such tag,
    and move or delete none. Do not re-run any run of this version, and find
    out how before you release anything. Once the next version is tagged, no
    run of this one uploads. If the command fails in any other way, or you
    cannot tell whether it finished, run it again until it prints the new tag
    or GitHub answers that the reference already exists.

    ```bash
    name=vX.Y.Z
    sha=SHA
    test -n "$name" && test -n "$sha" &&
      ref=$(gh api --hostname github.com "repos/Orhan-Said/htmail/git/ref/tags/$name" --jq .ref) &&
      test "$ref" = "refs/tags/$name" &&
      tag=$(gh api --hostname github.com "repos/Orhan-Said/htmail/commits/refs/tags/$name" --jq .sha) &&
      test "$tag" = "$sha" &&
      gh api --hostname github.com --method POST repos/Orhan-Said/htmail/git/refs -f ref="refs/tags/$name-given-up" -f sha="$sha"
    ```

    Then leave the version's tag where it is, fix the problem through a
    pull request, and release the next version as *Each release* says. A
    version is never tagged twice. The check reads a tag's version from the
    digits and dots right after its `v`, a missing number as 0, so
    `v2-test` reads as 2.0.0. The next version has to be later than every
    version read that way, a mistyped one included, or its run uploads
    nothing too. A tag that reads as the same version, as `v2-test` does
    beside `v2.0.0`, is not later, so neither stops the other's run. Of
    those, a give-up tag stops only the runs of the one tag it extends:
    `v2.0.0-given-up` stops those of `v2.0.0`, not those of `v2-test`.
    Runs GitHub no longer lists, or a release PyPI deleted, could hide that
    an earlier attempt at it reached PyPI, and nothing can show that none
    did. The *release tags: never move* ruleset keeps the tag in any case,
    admins included. Do not switch it to *Disabled*, and do not give anyone
    a bypass of it. Either one unfreezes every `v*` tag, including ones
    already on PyPI.
- **No run started for the tag.** GitHub starts no run for a tag made
  while Actions or `release.yml` is off, for a commit without
  `release.yml`, or for one whose message asks to skip workflows, such as
  with `[skip ci]`. It then answers as it does for a run since deleted, so
  nothing says whether a `pypi` job started. Leave the tag and the freeze
  as they are, and fix the cause: turn Actions or `release.yml` back on
  and run the setup check again, or merge a pull request that gives `main`
  a commit with `release.yml` and a message that does not ask to skip
  workflows. Then release the next version. The setup check you run
  before each tag reports Actions or `release.yml` turned off.
- **The `pypi` job failed.** PyPI uploads one file at a time, so some files
  may already be public. Look at https://pypi.org/project/htmail/X.Y.Z/#files
  before you do anything else. A `pypi` job rejected at its approval, or one
  whose run was cancelled before it started, is this case too. That attempt
  uploaded nothing, but an earlier attempt of the same run may have, so go by
  what PyPI shows, as for any failed `pypi` job. If GitHub offers no *Re-run
  failed jobs* for a rejected or cancelled run, *Re-run all jobs* is safe
  while PyPI has no file of the version.
  - If no file is there, fix the cause, such as a missing pending publisher,
    and choose *Re-run failed jobs*. To release another commit instead, give
    this version up as *The build, the checks or the smoke test failed*
    says, and release the next version.
  - If some files are there, the version is public. Leave the tag where it
    is. Choose *Re-run failed jobs*, never *Re-run all jobs*. A re-run of
    the failed job uploads the same files from the same build. PyPI answers
    a file it already has, with the same name and the same bytes, as a
    success (`_is_duplicate_file` in Warehouse's
    `warehouse/forklift/legacy.py`), so the upload goes on to the files it
    is missing. Re-running all jobs builds new files, which PyPI refuses
    with "File already exists".
  - Do it within 14 days of the first upload. After that PyPI accepts no new
    file for the release. GitHub also lets you re-run a job for 30 days only,
    and keeps the build's files as long as the repository's artifact
    retention setting says. The setup check requires at least 15 days, one
    more than PyPI's 14, because those start at the first upload, after the
    build.
  - If PyPI refuses the re-run of the failed job anyway, or that re-run can
    no longer happen, such as after those days or when GitHub offers only
    *Re-run all jobs*, the version is spent. Give it up as *The build, the
    checks or the smoke test failed* says, so that no later run of it
    uploads, and release the next one. This is the only case in which a
    version is given up while PyPI holds files of it, and those files stay
    public.
- **The `github-release` job failed.** The package is already on PyPI, so
  do not re-tag. PyPI never accepts a file name twice, even after you delete
  the file, so the fix for a broken upload is the next version.
  `gh release create` makes a draft, uploads each file to it and publishes
  it last. Run `gh release list -R github.com/Orhan-Said/htmail` and look
  for `vX.Y.Z`.
  - If it is not there, re-run only the `github-release` job.
  - If it is there as a *Draft*, delete the draft with
    `gh release delete -R github.com/Orhan-Said/htmail vX.Y.Z --yes`, which
    keeps the tag. Then re-run only the `github-release` job.
  - If it is there and not a draft, it was published with every file, so
    there is nothing to re-run. Never delete it: a published release is
    immutable, and GitHub takes no new release for the tag of one that was
    deleted.
