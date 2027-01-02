"""The shapes the code in docs/releasing.md may take: a backstop for the
maintainer's review of tests/releasing_code.py.

Nothing here reads shell. Each block of the guide must be exactly one of
BLOCKS, in that shape's fence language, and each inline span exactly one
of SPANS. A shape is literal text but for its placeholders: <version> is
a version, X.Y.Z or digits such as 1.2.3, <dev> a rehearsal version,
X.Y.Z.devN or digits such as 1.2.3.dev4, <sha> a commit, SHA or 40
lowercase hex digits, <object> a tag object, OBJECT or 40 lowercase hex
digits, and <pr> a pull request, PR or its number. A placeholder takes
the same value wherever it stands in one shape. Anything else fails,
however sh, gh or git would read it: another flag, host, repository or
endpoint, a line added, an expansion, a substitution, a here-document, a
wrapper, another shell, or a word the guide does not use.

The shapes change GitHub only through these: in the setup, five gh api
calls, for the protect main ruleset, release immutability, secret
scanning, Dependabot alerts and private vulnerability reporting; in each
release, gh workflow run, which starts a rehearsal of the noted
commit, and two gh api calls, for the tag object and the tag; after a
failed build, check or smoke test, a gh api call for the tag that gives
the version up; and after a failed github-release job, gh release
delete, which deletes a release or a draft and keeps its tag. No shape runs git. A shape changes only
with the guide's code and the maintainer's review.
"""
import re

from tests.markdown_code import Block

PLACEHOLDERS = {
    "version": r"X\.Y\.Z|[0-9]+\.[0-9]+\.[0-9]+",
    "dev": r"X\.Y\.Z\.devN|[0-9]+\.[0-9]+\.[0-9]+\.dev[0-9]+",
    "sha": r"SHA|[0-9a-f]{40}",
    "object": r"OBJECT|[0-9a-f]{40}",
    "pr": r"PR|[1-9][0-9]*",
}
PLACEHOLDER = re.compile("<(" + "|".join(PLACEHOLDERS) + ")>")


def _lines(*lines: str) -> str:
    """A block's shape: each line ends in a newline, as a block's text
    does."""
    return "".join(line + "\n" for line in lines)


# Each block of the guide, in the guide's order: its fence's language,
# which decides how GitHub shows it, and its shape.
BLOCKS = [
    # Setup step 2: update the protect main ruleset from its file.
    ("bash", _lines(
        'id=$(gh api --hostname github.com repos/Orhan-Said/htmail/rulesets --jq \'.[] | select(.name == "protect main") | .id\')',
        'gh api --hostname github.com --method PUT "repos/Orhan-Said/htmail/rulesets/$id" --input .github/rulesets/protect-main.json',
    )),
    # Setup step 3: turn on release immutability, secret scanning and
    # Dependabot alerts.
    ("bash", _lines(
        "gh api --hostname github.com --method PUT repos/Orhan-Said/htmail/immutable-releases",
        "gh api --hostname github.com --method PATCH repos/Orhan-Said/htmail -f 'security_and_analysis[secret_scanning][status]=enabled' --jq .security_and_analysis.secret_scanning.status",
        "gh api --hostname github.com --method PUT repos/Orhan-Said/htmail/vulnerability-alerts",
    )),
    # Setup step 3: turn on private vulnerability reporting.
    ("bash", _lines(
        "gh api --hostname github.com --method PUT repos/Orhan-Said/htmail/private-vulnerability-reporting",
    )),
    # Setup step 8: the setup check, which only reads.
    ("bash", _lines(
        "python3.12 tools/setup_check.py --repo Orhan-Said/htmail",
    )),
    # Each release, step 4: the picture check, which only reads.
    ("bash", _lines(
        "python3.12 tools/check_pictures.py htmail/presets",
    )),
    # Start a rehearsal of the noted commit.
    ("bash", _lines(
        "gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref main -f sha=<sha>",
    )),
    # Install a rehearsal build, with its dependencies from PyPI.
    ("bash", _lines(
        "python3.12 -m pip download --no-deps --only-binary :all: --index-url https://test.pypi.org/simple/ --dest rehearsal htmail==<dev>",
        "pipx install --python python3.12 ./rehearsal/htmail-<dev>-py3-none-any.whl",
    )),
    # The changelog's link references, which are not commands.
    ("markdown", _lines(
        "[Unreleased]: https://github.com/Orhan-Said/htmail/compare/v<version>...HEAD",
        "[<version>]: https://github.com/Orhan-Said/htmail/releases/tag/v<version>",
    )),
    # Each release, step 5: the commit the merge made, and the tests run
    # on main for that commit.
    ("bash", _lines(
        "gh pr view -R github.com/Orhan-Said/htmail <pr> --json state,baseRefName,mergeCommit",
    )),
    ("bash", _lines(
        "gh run list -R github.com/Orhan-Said/htmail --workflow tests.yml --branch main --event push --commit <sha> --limit 1 --json headSha,status,conclusion",
    )),
    # Each release, step 6: the latest rehearsal of the noted commit.
    ("bash", _lines(
        "gh run list -R github.com/Orhan-Said/htmail --workflow release.yml --event workflow_dispatch --commit <sha> --limit 1 --json headSha,status,conclusion",
    )),
    # Each release, step 7: while main still names the noted commit, make
    # the tag object for it, then the tag.
    ("bash", _lines(
        "sha=<sha>",
        "main=$(gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/heads/main --jq .object.sha) &&",
        '  test -n "$sha" && test "$main" = "$sha" &&',
        '  tag=$(gh api --hostname github.com --method POST repos/Orhan-Said/htmail/git/tags -f tag=v<version> -f message="htmail <version>" -f object="$sha" -f type=commit --jq .sha) &&',
        '  gh api --hostname github.com --method POST repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/v<version> -f sha="$tag"',
    )),
    # Each release, step 7, after a failure: the tag's commit, if any,
    # looked up first and again after the tag's ref.
    ("bash", _lines(
        "gh api --hostname github.com repos/Orhan-Said/htmail/commits/refs/tags/v<version> --jq .sha",
    )),
    # Then, when there is no commit: the tag's ref, if any, looked up after
    # each lookup of the commit.
    ("bash", _lines(
        'gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/tags/v<version> --jq \'.ref + " " + .object.type + " " + .object.sha\'',
    )),
    # Then, when the ref names a tag object: what that object names.
    ("bash", _lines(
        'gh api --hostname github.com repos/Orhan-Said/htmail/git/tags/<object> --jq \'.sha + " " + .object.type + " " + .object.sha\'',
    )),
    # After a failed build, check or smoke test: the tag that gives the
    # version up, on the noted commit, made only while the version's tag
    # names that commit. The version's tag is put in once, so the lookups
    # and the give-up tag name the same one, and GitHub has to answer the
    # first lookup with that very tag, since gh cuts a name at a # or a ?.
    ("bash", _lines(
        "name=v<version>",
        "sha=<sha>",
        'test -n "$name" && test -n "$sha" &&',
        '  ref=$(gh api --hostname github.com "repos/Orhan-Said/htmail/git/ref/tags/$name" --jq .ref) &&',
        '  test "$ref" = "refs/tags/$name" &&',
        '  tag=$(gh api --hostname github.com "repos/Orhan-Said/htmail/commits/refs/tags/$name" --jq .sha) &&',
        '  test "$tag" = "$sha" &&',
        '  gh api --hostname github.com --method POST repos/Orhan-Said/htmail/git/refs -f ref="refs/tags/$name-given-up" -f sha="$sha"',
    )),
]

# Each span of the guide.
SPANS = [
    # Files and names in the checkout and on GitHub: files, workflows,
    # jobs and environments, the branch, the owner and the package, runner
    # variables and gh's environment variables.
    ".github/actions",
    ".github/rulesets/protect-main.json",
    ".github/rulesets/release-tags-create.json",
    ".github/rulesets/release-tags-freeze.json",
    ".github/workflows/release.yml",
    "htmail/config.py",
    "tests/test_rulesets.py",
    "tests/test_tests_workflow.py",
    "tools/release-requirements.txt",
    "CHANGELOG.md",
    "SECURITY.md",
    "pyproject.toml",
    "VERSION",
    "release.yml",
    "tests.yml",
    "tests",
    "pypi",
    "testpypi",
    "github-release",
    "main",
    "Orhan-Said",
    "htmail",
    "LINUX_RUNNER",
    "MACOS_RUNNER",
    "GH_HOST",
    "GH_REPO",
    # Text the guide quotes: a tag pattern, a check's name, a ruleset
    # entry, a commit message marker, changelog headings, a tag's ref,
    # answers GitHub gives, a function and a file in Warehouse, a workflow
    # key, an HTTP method, git settings it does not use, a package someone
    # could upload to TestPyPI, and a command the workflow runs.
    "v*",
    "!",
    "windows locking",
    '{ "context": "windows locking", "integration_id": 15368 }',
    "[skip ci]",
    "## [Unreleased]",
    "## [<version>] - YYYY-MM-DD",
    "refs/tags/v<version>",
    "No commit found for SHA: refs/tags/v<version> (HTTP 422)",
    "Not Found (HTTP 404)",
    "_is_duplicate_file",
    "warehouse/forklift/legacy.py",
    "if:",
    "PUT",
    "origin",
    "insteadOf",
    "flask",
    "--extra-index-url",
    "gh release create",
    # Values the reader reads or puts in: versions, a commit, a pull
    # request, a workflow input, and fields and states gh prints.
    "v",
    "v<version>",
    "v<version>-given-up",
    "v2-test",
    "v2.0.0rc1",
    "v2.0.0rc1-given-up",
    "<dev>",
    "<sha>",
    "<object>",
    "<pr>",
    "sha",
    "MERGED",
    "mergeCommit",
    "oid",
    "completed",
    "success",
    # Programs and commands.
    "gh",
    "test",
    "python3",
    "python3.12",
    "pipx upgrade htmail",
    "gh release list -R github.com/Orhan-Said/htmail",
    "gh release delete -R github.com/Orhan-Said/htmail v<version> --yes",
]

# The spans the reader reads and never runs: a tag pattern, a pattern's
# first character, a check's name and a status check's JSON, text for a
# commit message or CHANGELOG.md, and errors gh prints. Each would fail a
# check in tests/test_guide_rules.py as code the reader runs, so that file
# reads every other span as code the reader runs, and
# tests/test_guide_code.py pins each sentence of the guide that holds one.
READ_ONLY_SPANS = (
    "v*", "!", "windows locking",
    '{ "context": "windows locking", "integration_id": 15368 }',
    "[skip ci]", "## [Unreleased]", "## [<version>] - YYYY-MM-DD",
    "No commit found for SHA: refs/tags/v<version> (HTTP 422)",
    "Not Found (HTTP 404)")


def _pattern(shape: str) -> re.Pattern[str]:
    """shape as a pattern: literal text but for its placeholders, each the
    same value wherever it stands."""
    parts, named = [], set()
    for i, part in enumerate(PLACEHOLDER.split(shape)):
        if i % 2 == 0:
            parts.append(re.escape(part))
        elif part in named:
            parts.append(f"(?P={part})")
        else:
            named.add(part)
            parts.append(f"(?P<{part}>{PLACEHOLDERS[part]})")
    return re.compile("".join(parts))


def matches(shape: str, text: str) -> bool:
    """Whether text is shape, with its placeholders filled."""
    return _pattern(shape).fullmatch(text) is not None


def allowed_block(block: Block) -> bool:
    """Whether block is one of BLOCKS, in that shape's language."""
    return any(block.language == language and matches(shape, block.code)
               for language, shape in BLOCKS)


def allowed_span(text: str) -> bool:
    """Whether text, a span, is one of SPANS."""
    return any(matches(shape, text) for shape in SPANS)
