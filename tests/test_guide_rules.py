"""tests/guide_rules.py lets the guide's code take only its approved
shapes. Each case here is refused because it is none of them, however sh,
gh or git would read it: the judges or the maintainer found each one, and
the cases before round 21 are the ones the old rules were written for."""
import re

import pytest

from tests.guide_rules import (
    BLOCKS,
    READ_ONLY_SPANS,
    SPANS,
    allowed_block,
    allowed_span,
)
from tests.markdown_code import Block
from tests.shell_words import read_shell

BROKEN = [
    # A continuation, a comment or a redirection hides the host gh uses.
    ("gh api --hostname github.com repos/Orhan-Said/htmail/x \\\n"
     "  --hostname 127.0.0.1"),
    "gh api repos/Orhan-Said/htmail/x # --hostname github.com",
    ("gh api --hostname github.com repos/Orhan-Said/htmail/x "
     "&>/dev/null --hostname 127.0.0.1"),
    "gh api --hostname=127.0.0.1 repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com --hostname=x repos/Orhan-Said/htmail/x",
    'gh api --hostname "$HOST" repos/Orhan-Said/htmail/x',
    # A URL, another repository, or a path out of this one.
    "gh api --hostname github.com https://x.example/repos/Orhan-Said/htmail",
    "gh api --hostname github.com repos/Orhan-Said/htmail-evil/x",
    "gh api --hostname github.com repos/other/htmail/x",
    "gh api --hostname github.com repos/Orhan-Said/htmail/../../other/x",
    "gh api --hostname github.com repos/Orhan-Said/htmail/%2e%2e/x",
    "gh api --hostname github.com repos/{owner}/{repo}/x",
    "gh api --hostname github.com repos/Orhan-Said/htmail/x repos/other/x",
    # Each spelling of a write.
    "gh api --hostname github.com --method=DELETE repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com -XDELETE repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com -iX DELETE repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com -f sha=1 repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com -Fforce=true repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com --raw-field=a=1 repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com --input=x.json repos/Orhan-Said/htmail/x",
    ("gh api --hostname github.com --method PUT "
     "repos/Orhan-Said/htmail/rulesets/1 --input x.json"),
    "gh -R github.com/Orhan-Said/htmail api -X DELETE repos/other/x",
    # The repository of every other gh command.
    "gh release list",
    "gh release list -Rgithub.com/other/htmail",
    "gh release list -R github.com/Orhan-Said/htmail --repo other/htmail",
    "gh release list --repo=github.com/other/htmail",
    "gh release list -R Orhan-Said/htmail",
    "gh release delete -R github.com/Orhan-Said/htmail v1 --cleanup-tag",
    ("gh release delete -R github.com/Orhan-Said/htmail v1 "
     "--cleanup-tag=true"),
    # git push, in each spelling that deletes or forces.
    "git push origin --delete v1",
    "git push -d origin v1",
    "git push --del origin v1",
    "git push -ud origin v1",
    "git push --force origin v1",
    "git push -f origin v1",
    "git push --force-with-lease origin v1",
    "git push --force-with-lease=v1 origin v1",
    "git push --mirror origin",
    "git push --prune origin",
    "git push origin +v1",
    "git push origin '+v1'",
    "git push origin :refs/tags/v1",
    'git push origin ":v1"',
    "git push origin v1:refs/tags/v2",
    "/usr/lib/git-core/git-push -d origin v1",
    'echo "$(git push -d origin v1)"',
    # git tag, likewise.
    "git tag -d v1",
    "git tag --delete v1",
    "git tag --del v1",
    "git tag -fa v1 -m x",
    "git tag -af v1 -m x",
    "git tag -a v1 -m x -f",
    "git tag --force v1",
    # Options, aliases and indirection that rename a command.
    "git -c alias.p='push -d' p origin v1",
    "git config alias.p 'push -d'",
    "git --exec-path=/tmp push origin v1",
    "c=gh; $c api -X DELETE repos/Orhan-Said/htmail/x",
    "`echo gh` api repos/x",
    "command $c api repos/x",
    "gh $sub repos/x -R github.com/Orhan-Said/htmail",
    "bash -c 'gh api -X DELETE repos/x'",
    "eval gh api repos/x",
    "python3 -c \"import os; os.system('git push -d origin v1')\"",
]

# Round 21 of the judges' review: spellings that sh, bash, gh or git read
# otherwise than the old parser of shell commands did.
ROUND_21 = [
    # Expansions, quoting and substitutions.
    "git push $(echo --delete) origin v1",
    "git push $'--del' origin v1",
    "gh api --hostname github.com repos/Orhan-Said/htmail/$(echo ../../etc)",
    "gh api --hostname github.com repos/X/v1$( # \"\n) -X DELETE # \"",
    "git tag -a v1 -F <(echo x) -f",
    'echo "`\\"git\\" push -d origin v1`"',
    "cat <<EOF\n$(git push -d origin v1)\nEOF",
    # Wrappers, shells and environments that rename or reconfigure git.
    "env -u git git push -d origin v1",
    "/bin/sh -c 'git\"\" push -d origin v1'",
    "c=gh; /usr/bin/env $c api -X DELETE repos/other/x",
    ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p "
     "GIT_CONFIG_VALUE_0='!echo x' git p origin v1"),
    "git send-pack --force origin refs/tags/v1",
    "git update-ref -d refs/tags/v1",
    # A required flag held as another option's value, or after --.
    "gh api --jq --hostname=github.com repos/Orhan-Said/htmail/rulesets",
    "gh api --header --hostname=github.com repos/Orhan-Said/htmail/rulesets",
    "gh run list --workflow --repo=github.com/Orhan-Said/htmail --limit 1",
    "gh release list -- -R github.com/Orhan-Said/htmail",
    # git transport to another place, or with pruning or forcing.
    "git push https://evil.example/other.git refs/tags/vX.Y.Z",
    "git push file:///tmp/other.git refs/tags/vX.Y.Z",
    "git fetch https://evil.example/other.git main",
    "git fetch --prune-tags origin",
    "git fetch origin +refs/tags/evil:refs/tags/vX.Y.Z",
    ("git config url.file:///tmp/other.git.insteadOf "
     "https://github.com/Orhan-Said/htmail.git"),
]

# Each approved shape with one thing changed.
CHANGED = [
    # Step 7 before it stopped on a failed lookup or an empty SHA.
    ("sha=SHA\n"
     'test "$(gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/'
     'heads/main --jq .object.sha)" = "$sha" &&\n'
     "  tag=$(gh api --hostname github.com --method POST "
     "repos/Orhan-Said/htmail/git/tags -f tag=vX.Y.Z -f message=\"htmail "
     'X.Y.Z" -f object="$sha" -f type=commit --jq .sha) &&\n'
     "  gh api --hostname github.com --method POST "
     'repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/vX.Y.Z -f sha="$tag"'),
    # Step 5 before it took the SHA from the pull request.
    ("gh run list -R github.com/Orhan-Said/htmail --workflow tests.yml "
     "--branch main --event push --limit 1 --json headSha,status,conclusion"),
    # Another pull request's number, or not one.
    ("gh pr view -R github.com/Orhan-Said/htmail 0 --json "
     "state,baseRefName,mergeCommit"),
    ("gh pr view -R github.com/Orhan-Said/htmail 1x --json "
     "state,baseRefName,mergeCommit"),
    ("gh pr view -R github.com/Orhan-Said/htmail --json "
     "state,baseRefName,mergeCommit"),
    # A rehearsal that names no commit, or not as its one input.
    "gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref main",
    ("gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref main "
     "-f sha=main"),
    ("gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref main "
     "-F sha=SHA"),
    ("gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref main "
     "-f sha=SHA -f other=x"),
    ("id=$(gh api --hostname example.com repos/Orhan-Said/htmail/rulesets "
     "--jq '.[] | select(.name == \"protect main\") | .id')\n"
     "gh api --hostname github.com --method PUT "
     "\"repos/Orhan-Said/htmail/rulesets/$id\" "
     "--input .github/rulesets/protect-main.json"),
    ("gh api --hostname github.com --method DELETE "
     "repos/Orhan-Said/htmail/private-vulnerability-reporting"),
    ("gh api --hostname github.com --method PUT "
     "repos/Orhan-Said/htmail/private-vulnerability-reporting "),
    # A protection turned off, or another setting of the repository changed.
    ("gh api --hostname github.com --method DELETE "
     "repos/Orhan-Said/htmail/immutable-releases"),
    ("gh api --hostname github.com --method DELETE "
     "repos/Orhan-Said/htmail/vulnerability-alerts"),
    ("gh api --hostname github.com --method PATCH repos/Orhan-Said/htmail "
     "-f 'security_and_analysis[secret_scanning][status]=disabled' "
     "--jq .security_and_analysis.secret_scanning.status"),
    ("gh api --hostname github.com --method PATCH repos/Orhan-Said/htmail "
     "-f visibility=private"),
    "python3.12 tools/setup_check.py --repo Orhan-Said/htmail-evil",
    "python3.12 tools/check_pictures.py htmail/presets/../elsewhere",
    "gh workflow run -R github.com/Orhan-Said/htmail release.yml --ref other",
    ("gh workflow run -R github.com/Orhan-Said/htmail release.yml "
     "--ref main\ngit push -d origin v1"),
    ("python3.12 -m pip download --no-deps --only-binary :all: "
     "--index-url https://test.pypi.org/simple/ --extra-index-url "
     "https://x.example/ --dest rehearsal htmail==X.Y.Z.devN\n"
     "pipx install --python python3.12 "
     "./rehearsal/htmail-X.Y.Z.devN-py3-none-any.whl"),
    ("gh run list -R github.com/Orhan-Said/htmail --workflow tests.yml "
     "--branch main --event push --limit 1 && gh release delete v1"),
    "gh release list -R github.com/Orhan-Said/htmail --limit 1",
    ("gh release delete -R github.com/Orhan-Said/htmail vX.Y.Z --yes "
     "--cleanup-tag"),
    "pipx upgrade htmail --index-url https://x.example/",
    # Each release, steps 5 and 7, before round 21: no SHA to note, and a
    # tag made through git transport, which insteadOf can send elsewhere.
    ("gh run list -R github.com/Orhan-Said/htmail --workflow tests.yml "
     "--branch main --event push --limit 1"),
    ("git fetch https://github.com/Orhan-Said/htmail.git main &&\n"
     '  git tag -a vX.Y.Z -m "htmail X.Y.Z" FETCH_HEAD &&\n'
     "  git push https://github.com/Orhan-Said/htmail.git refs/tags/vX.Y.Z"),
    # The give-up step before the judges of 0ec0cfd..0a03612: it made the
    # give-up tag without looking up what the version's tag names. And the
    # step giving up a version other than the one it looked up.
    ("gh api --hostname github.com --method POST "
     "repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/vX.Y.Z-given-up "
     "-f sha=SHA"),
    ("sha=SHA\n"
     "tag=$(gh api --hostname github.com repos/Orhan-Said/htmail/commits/"
     "refs/tags/v1.2.3 --jq .sha) &&\n"
     '  test -n "$sha" && test "$tag" = "$sha" &&\n'
     "  gh api --hostname github.com --method POST "
     "repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/v1.2.4-given-up "
     '-f sha="$sha"'),
    # The give-up step before the judges of 0a03612..a050b0d: it took the
    # version's tag in two places, so a maintainer could look one up and
    # give up another.
    ("sha=SHA\n"
     "tag=$(gh api --hostname github.com repos/Orhan-Said/htmail/commits/"
     "refs/tags/vX.Y.Z --jq .sha) &&\n"
     '  test -n "$sha" && test "$tag" = "$sha" &&\n'
     "  gh api --hostname github.com --method POST "
     "repos/Orhan-Said/htmail/git/refs -f ref=refs/tags/vX.Y.Z-given-up "
     '-f sha="$sha"'),
    # The give-up step before the judges of a050b0d..fd07b06: it did not
    # check that GitHub found the very tag it looked up, so a name gh cuts
    # at a # or a ? was looked up as one tag and given up as another.
    ('name=vX.Y.Z\n'
     'sha=SHA\n'
     'test -n "$name" && test -n "$sha" &&\n'
     '  tag=$(gh api --hostname github.com "repos/Orhan-Said/htmail/'
     'commits/refs/tags/$name" --jq .sha) &&\n'
     '  test "$tag" = "$sha" &&\n'
     "  gh api --hostname github.com --method POST "
     "repos/Orhan-Said/htmail/git/refs -f "
     'ref="refs/tags/$name-given-up" -f sha="$sha"'),
]


@pytest.mark.parametrize("code", [*BROKEN, *ROUND_21, *CHANGED])
def test_code_of_no_approved_shape_is_refused(code):
    assert allowed_block(Block("bash", code + "\n")) is False
    assert allowed_span(code) is False


def fill(shape, **values):
    return re.sub(r"<(\w+)>", lambda found: values[found[1]], shape)


@pytest.mark.parametrize("values", [
    {"version": "X.Y.Z", "dev": "X.Y.Z.devN", "sha": "SHA",
     "object": "OBJECT", "pr": "PR"},
    {"version": "1.20.3", "dev": "1.20.3.dev45", "sha": "0123456789abcdef" * 2
     + "01234567", "object": "fedcba9876543210" * 2 + "76543210",
     "pr": "105"},
])
def test_each_shape_takes_the_guide_s_placeholders_or_real_values(values):
    assert [allowed_block(Block(language, fill(shape, **values)))
            for language, shape in BLOCKS] == [True] * len(BLOCKS)
    assert [allowed_span(fill(shape, **values)) for shape in SPANS] == [
        True] * len(SPANS)


def test_a_placeholder_stands_for_one_value_throughout_its_shape():
    links = ("[Unreleased]: https://github.com/Orhan-Said/htmail/compare/"
             "v{0}...HEAD\n[{1}]: https://github.com/Orhan-Said/htmail/"
             "releases/tag/v{2}\n")
    def link_block(*versions):
        return Block("markdown", links.format(*versions))

    assert allowed_block(link_block("1.2.3", "1.2.3", "1.2.3")) is True
    assert allowed_block(link_block("1.2.3", "1.2.4", "1.2.3")) is False
    assert allowed_block(link_block("X.Y.Z", "X.Y.Z", "1.2.3")) is False
    install = ("python3.12 -m pip download --no-deps --only-binary :all: "
               "--index-url https://test.pypi.org/simple/ --dest rehearsal "
               "htmail=={0}\npipx install --python python3.12 "
               "./rehearsal/htmail-{1}-py3-none-any.whl\n")
    assert allowed_block(Block(
        "bash", install.format("1.2.3.dev4", "1.2.3.dev4"))) is True
    assert allowed_block(Block(
        "bash", install.format("1.2.3.dev4", "1.2.3.dev5"))) is False


TAG_STEP = (
    "sha={sha}\n"
    "main=$(gh api --hostname github.com repos/Orhan-Said/htmail/git/ref/"
    "heads/main --jq .object.sha) &&\n"
    '  test -n "$sha" && test "$main" = "$sha" &&\n'
    "  tag=$(gh api --hostname github.com --method POST "
    "repos/Orhan-Said/htmail/git/tags -f tag=v{tag} -f message=\"htmail "
    '{message}" -f object={object} -f type=commit --jq .sha) &&\n'
    "  gh api --hostname github.com --method POST "
    'repos/Orhan-Said/htmail/git/refs -f ref={ref} -f sha="$tag"\n')


def tag_step(sha="SHA", tag="X.Y.Z", message="X.Y.Z", object='"$sha"',
             ref="refs/tags/vX.Y.Z"):
    return Block("bash", TAG_STEP.format(sha=sha, tag=tag, message=message,
                                         object=object, ref=ref))


def test_the_tag_step_takes_only_a_sha_and_one_version():
    assert allowed_block(tag_step()) is True
    assert allowed_block(tag_step(
        sha="0123456789abcdef" * 2 + "01234567", tag="1.2.3",
        message="1.2.3", ref="refs/tags/v1.2.3")) is True
    changed = [tag_step(sha="main"), tag_step(sha="1" * 39),
               tag_step(sha="A" * 40), tag_step(sha="$(cat noted)"),
               tag_step(message="1.2.3"), tag_step(ref="refs/tags/v1.2.3"),
               tag_step(ref="refs/heads/main"), tag_step(object="main"),
               *(Block("bash", tag_step().code.replace(old, new))
                 for old, new in [("&&\n  tag=", "\n  tag="),
                                  ('test -n "$sha" && ', ""),
                                  (") &&\n  test -n", ")\n  test -n")])]
    assert [allowed_block(code) for code in changed] == [False] * len(changed)


@pytest.mark.parametrize("version", ["1.2", "1.2.3;", "$V", "1.2.3 -R x",
                                     "X.Y.Z.devN", "１.2.3", "1.2.3\n"])
def test_a_placeholder_takes_only_its_own_characters(version):
    assert allowed_span("gh release delete -R github.com/Orhan-Said/htmail "
                        f"v{version} --yes") is False


@pytest.mark.parametrize("word", ["main", "if:", "X.Y.Z.devN", "gh",
                                  "--extra-index-url", "LINUX_RUNNER"])
def test_a_word_the_guide_uses_is_allowed_as_a_span(word):
    assert allowed_span(word) is True


@pytest.mark.parametrize("word", ["reboot", "shutdown", "sudo", "rm", "bash",
                                  "api.example.com", "github.com", "vim",
                                  "testpypi.example", "MERGE", "Main"])
def test_a_plain_word_the_guide_does_not_use_is_refused(word):
    """A span is exactly one of SPANS, a plain word too: run alone, a word
    such as reboot is a program, and a bare hostname can be where a reader
    sends something."""
    assert allowed_span(word) is False


GUIDE_VALUES = {"version": "X.Y.Z", "dev": "X.Y.Z.devN", "sha": "SHA",
                "object": "OBJECT", "pr": "PR"}


@pytest.mark.parametrize("language, shape", BLOCKS)
def test_a_block_in_another_language_is_refused(language, shape):
    """GitHub shows a block by its fence's language: a math fence is drawn
    as math, and an unmarked one is not highlighted as a shell."""
    code = fill(shape, **GUIDE_VALUES)
    others = [None, "sh", "shell", "console", "math", "text", "Bash",
              "markdown" if language == "bash" else "bash"]
    assert [allowed_block(Block(other, code)) for other in others] == [
        False] * len(others)


@pytest.mark.parametrize("word", ["tools/retag.sh", "./x", "~", "$x", "*",
                                  "a b", "x;y", "`x`", "'x'", "", "é"])
def test_a_span_with_a_slash_space_or_shell_character_is_refused(word):
    """None of these is one of SPANS: a path to a script in the
    checkout, an expansion or an empty span."""
    assert allowed_span(word) is False


# gh as a word in any case. A word joined to it by a letter, a digit or
# _, such as GH_HOST, is another name, not gh.
GH = re.compile(r"\bgh\b", re.IGNORECASE)
# What may stand before a gh that runs: nothing, a space, a newline, or
# the ( of a command substitution.
GH_BEFORE = ("", " ", "\n", "(")
# gh, then one space and a command of one or two lowercase words, each
# followed by a single space, the end of a line or the end of the text.
# The quantifiers are possessive: a second word that does not end there,
# such as delete-all, fails the match instead of leaving the first word
# to be read alone.
GH_COMMAND = re.compile(r" ([a-z]++(?: [a-z]++)?+)(?= |\n|$)")


def gh_uses(shapes):
    """The gh commands in shapes, sorted, and each shape with a use of gh
    it cannot read, once for each such use. A use it reads is lowercase
    gh after nothing, a space, a newline or (, then one space and a
    command, on a line with no tab, carriage return or double space after
    gh."""
    commands, unread = set(), []
    for shape in shapes:
        for found in GH.finditer(shape):
            before = shape[found.start() - 1:found.start()]
            line = shape[found.end():].split("\n", 1)[0]
            command = GH_COMMAND.match(shape, found.end())
            if (found.group() != "gh" or before not in GH_BEFORE
                    or any(mark in line for mark in ("\t", "\r", "  "))
                    or command is None):
                unread.append(shape)
            else:
                commands.add(command.group(1))
    return sorted(commands), unread


def builds_a_name(shape):
    """Whether the shell could build a command name in shape from pieces
    of text, or from text the shape does not show, or run a command in a
    way the reader does not follow: read_shell refuses something in it."""
    return read_shell(shape).refused != []


# The one markdown block: the changelog's link references, which are text
# for CHANGELOG.md, so the reader never runs them.
CHANGELOG_LINKS = (
    "[Unreleased]: https://github.com/Orhan-Said/htmail/compare/"
    "v<version>...HEAD\n"
    "[<version>]: https://github.com/Orhan-Said/htmail/releases/tag/"
    "v<version>\n")
# The commands the blocks run, and those a span that is more than a name
# alone runs. A span that is a name alone is one word, which SPANS pins.
BLOCK_COMMANDS = ["gh", "pipx", "python3.12", "test"]
SPAN_COMMANDS = ["gh", "pipx"]
# The variables the shapes set: the ruleset's id, in the tag step the
# noted commit, main's commit and the tag object, and in the give-up step
# the version's tag, the ref GitHub found for it and the commit it names.
VARIABLES = ["id", "main", "name", "ref", "sha", "tag"]


def runnable(blocks, spans, read_only=READ_ONLY_SPANS):
    """The shapes the reader may run among blocks, as (language, shape)
    pairs, and spans: each block but a markdown one, and each span but a
    read-only one."""
    return ([shape for language, shape in blocks if language != "markdown"]
            + [span for span in spans if span not in read_only])


def built_names(blocks, spans):
    """The shapes the reader may run among blocks and spans in which the
    shell could build a command name."""
    return [shape for shape in runnable(blocks, spans)
            if builds_a_name(shape)]


def commands_run(shapes):
    """The commands shapes run, sorted."""
    return sorted({name for shape in shapes
                   for name in read_shell(shape).names})


def variables_set(shapes):
    """The variables shapes set, sorted."""
    return sorted({name for shape in shapes
                   for name in read_shell(shape).assigned})


# A plain word: letters, digits, ., _, /, : and -, with a placeholder
# standing in for letters. No quote, space, operator or expansion.
PLAIN_WORD = re.compile(r"(?:[A-Za-z0-9._/:-]|<[a-z]+>)+")


def a_name(span):
    """Whether span reads as a name alone: one plain word, from its first
    character to its last, which the reader reads as one command's name
    with nothing it refuses and no assignment, so no operator, space,
    newline, substitution or second command, before it or after it."""
    reading = read_shell(span)
    return (PLAIN_WORD.fullmatch(span) is not None
            and len(reading.names) == 1
            and reading.assigned == [] and reading.refused == [])


def more_than_a_name(spans):
    """The spans that are more than a name alone."""
    return [span for span in spans if not a_name(span)]


def pinned(blocks, spans, read_only=READ_ONLY_SPANS):
    """What the checks below pin, among the shapes the reader may run: the
    shapes that build a command name, the commands the blocks run, those
    the spans that are more than a name run, and the variables all of
    them set."""
    blocks_run = runnable(blocks, [], read_only)
    spans_run = runnable([], spans, read_only)
    return ([shape for shape in [*blocks_run, *spans_run]
             if builds_a_name(shape)],
            commands_run(blocks_run),
            commands_run(more_than_a_name(spans_run)),
            variables_set([*blocks_run, *spans_run]))


# What the checks below pin for the guide's shapes.
GUIDE = ([], BLOCK_COMMANDS, SPAN_COMMANDS, VARIABLES)


def test_the_shapes_run_only_the_approved_gh_commands():
    """Besides the writes above and gh release delete, which deletes a
    failed release and keeps its tag, gh only reads: it looks up rulesets,
    refs, runs, a pull request and releases. gh release create is quoted
    as a command the workflow runs, not one the reader runs. Every use of
    gh in the shapes, but for the span that is gh alone, is gh, one space
    and its command, and no shape builds a command name from pieces of
    text, so no form of it is left out of this list."""
    commands, unread = gh_uses([*(shape for _, shape in BLOCKS),
                                *(span for span in SPANS if span != "gh")])
    assert unread == []
    assert commands == [
        "api", "pr view", "release create", "release delete", "release list",
        "run list", "workflow run"]


def test_the_gh_check_reads_a_command_and_its_arguments():
    assert gh_uses(["gh release delete -R github.com/x/y v1.2.3 --yes",
                    "x=$(gh api --hostname github.com repos/x/y --jq .sha)",
                    "gh pr view -R github.com/x/y 7"]) == (
        ["api", "pr view", "release delete"], [])


@pytest.mark.parametrize("text", [
    "gh -R github.com/Orhan-Said/htmail release delete v1.2.3 --yes",
    "gh  release delete v1.2.3", "gh\trelease delete v1.2.3",
    "'gh' release delete v1.2.3", '"gh" release delete v1.2.3',
    "gh release\tdelete v1.2.3", "echo x | gh", "gh-pages", "gh",
    "gh release delete\tv1.2.3", "gh release delete-all v1.2.3",
    "gh release delete v1.2.3\t--yes", "gh release delete v1.2.3  --yes",
    "gh release delete v1.2.3\r", "/usr/bin/gh release delete v1.2.3",
    "foo-gh release delete v1.2.3", "GH release delete v1.2.3",
    "Gh release delete v1.2.3"])
def test_the_gh_check_reports_a_use_it_cannot_read(text):
    """A flag before the command, quotes, a path or another word joined
    to gh, gh in capitals, or a tab, a carriage return or more than one
    space on its line would let gh, or a program named like it, run a
    command the list above does not show. So would a second word that
    does not end where the command must, such as delete-all, if the
    check then read the first word alone."""
    assert gh_uses([text]) == ([], [text])


def test_the_gh_check_skips_a_longer_name_that_holds_gh():
    """GH_HOST and GH_REPO are gh's environment variables, not gh."""
    assert gh_uses(["GH_HOST", "GH_REPO=x", "ghost", "xgh", "gh_x"]) == (
        [], [])


def test_no_shape_builds_a_command_name_from_pieces():
    """gh_uses finds gh only where it is written out. In no shape the
    reader may run does the shell build a command's name from pieces of
    text, or from text the shape does not show, so none can build gh, or
    another command name, that the list above would not show. The reader
    may run every block and span but the markdown block and the read-only
    spans."""
    assert built_names(BLOCKS, SPANS) == []


def test_the_blocks_run_only_the_approved_commands():
    """Each command in a block is gh, pipx, python3.12 or test, named in
    plain text, so no block runs a command through another, as command,
    env, eval, exec, xargs or sh -c would. python3.12 and pipx do run code
    their arguments name, so the tests below pin each shape that runs
    one."""
    assert commands_run(runnable(BLOCKS, [])) == BLOCK_COMMANDS


def run_python_or_pipx(shapes):
    """The shapes that run python3.12 or pipx, each whole, wherever in it
    either runs: first on a line, after another command or inside a
    substitution."""
    return [shape for shape in shapes
            if {"python3.12", "pipx"} & set(read_shell(shape).names)]


@pytest.mark.parametrize("text", [
    # Found by the judges of a66bc60..c64ab36: python3.12 or pipx run
    # after another command on the line, or on a line of their own.
    'test -n "$sha" && python3.12 -c x',
    "test -n x || pipx run x",
    "test -n x | python3.12",
    "test -n x\npython3.12 -c x",
])
def test_a_shape_that_runs_python_or_pipx_anywhere_is_pinned_whole(text):
    assert run_python_or_pipx([text]) == [text]


def test_python_and_pipx_run_only_the_two_checks_pip_and_python():
    """python3.12 runs the setup check, the picture check, pip, which
    downloads a rehearsal build, or nothing named, and pipx installs that
    build with python3.12 or upgrades htmail. Each shape that runs either is pinned whole, so
    no other command in it can hand them code to run."""
    assert run_python_or_pipx(runnable(BLOCKS, SPANS)) == [
        "python3.12 tools/setup_check.py --repo Orhan-Said/htmail\n",
        "python3.12 tools/check_pictures.py htmail/presets\n",
        ("python3.12 -m pip download --no-deps --only-binary :all: "
         "--index-url https://test.pypi.org/simple/ --dest rehearsal "
         "htmail==<dev>\n"
         "pipx install --python python3.12 "
         "./rehearsal/htmail-<dev>-py3-none-any.whl\n"),
        "python3.12",
        "pipx upgrade htmail",
    ]


def test_each_span_that_is_more_than_a_name_runs_gh_or_pipx():
    """Each span the reader may run that is more than a name alone runs
    gh or pipx, so none runs a command through another. A span that is a
    name alone is one word, which SPANS pins: no operator, substitution
    or assignment, even with no space around it, makes a span a name."""
    assert commands_run(more_than_a_name(runnable([], SPANS))) == (
        SPAN_COMMANDS)


@pytest.mark.parametrize("span, name", [
    ("main", True), ("v<version>", True), ("--extra-index-url", True),
    ("if:", True), (".github/rulesets/protect-main.json", True),
    ("pipx upgrade htmail", False), ("sha=$(reboot)", False),
    ("true&&reboot", False), ("eval;rm", False), ("true|sh", False),
    ("x=1", False), ("$(reboot)", False), ("`reboot`", False),
    ("a>b", False), ("reboot;", False), (";reboot", False),
    ("&&reboot", False), ("reboot|", False), ("reboot&", False),
    ("reboot\n", False), (" reboot", False), ("reboot\t", False),
    ("python3;", False), ("'reboot'", False), ('"reboot"', False)])
def test_a_span_is_a_name_only_as_one_plain_word(span, name):
    assert a_name(span) is name


def test_the_shapes_set_only_the_variables_they_look_up():
    """The shapes set only id, main, name, ref, sha and tag, so none sets a
    variable
    that changes what bash runs, such as PATH, BASH_ENV or
    PROMPT_COMMAND."""
    assert variables_set(runnable(BLOCKS, SPANS)) == VARIABLES


@pytest.mark.parametrize("text", [
    # Found by the judges of 614380c..eeceeed: a variable that changes
    # which program a name runs, or what bash runs at its start or before
    # each prompt, and a command that runs a command its arguments name.
    ("PATH=.venv/bin:/usr/bin:/bin python3.12 tools/setup_check.py "
     "--repo Orhan-Said/htmail"),
    "PROMPT_COMMAND='\"g\"h release delete v1'",
    "BASH_ENV=x gh api x",
    "c=g; d=h; env $c$d release delete v1",
    'command "g"h release delete v1',
    "x=1",
])
def test_a_block_that_runs_more_than_its_commands_fails_a_check(text):
    assert pinned([*BLOCKS, ("bash", text)], SPANS) != GUIDE


@pytest.mark.parametrize("text", [
    # Found by the judges of 614380c..eeceeed: a span that runs a command
    # through another, which runs a command its arguments name.
    "c=printf; env $c HIDDEN",
    'env "g"h release delete v1',
    'command "g"h release delete v1',
    'eval "g"h release delete v1',
    'exec "g"h release delete v1',
    'builtin eval "g"h release delete v1',
    "trap '\"g\"h release delete v1' EXIT",
    "alias gh='\"g\"h release delete v1'",
    "sh -c 'gh release delete v1'",
    "PATH=/tmp gh api x",
    # Found by the judges of a66bc60..c64ab36: a span of one word with no
    # space that still runs a command, or more than one.
    "sha=$(reboot)",
    "true&&reboot",
    "eval;rm",
    "true|sh",
    # Found by the judges of 46ee7f2..f7d52c4: a span of one command with
    # an operator, a space or a newline before or after it.
    "reboot;",
    ";reboot",
    "&&poweroff",
    "poweroff|",
    "reboot\n",
    " reboot ",
    "'reboot'",
])
def test_a_span_that_runs_a_command_through_another_fails_a_check(text):
    assert pinned(BLOCKS, [*SPANS, text]) != GUIDE


def test_the_name_check_runs_every_span_but_the_read_only_ones():
    """A span the reader may copy and run is checked as code the reader
    runs, so a glob in it is found. A read-only span is not read."""
    glob = "gh release delete -R github.com/Orhan-Said/htmail v* --yes"
    assert built_names([], [glob, "v*"]) == [glob]


@pytest.mark.parametrize("language", [
    None, "bash", "sh", "shell", "console", "text", "Bash"])
def test_the_name_check_runs_a_block_in_any_language_but_markdown(language):
    """A block in any language but markdown, whose block is text for
    CHANGELOG.md, is checked as code the reader runs."""
    assert built_names([(language, "g* api x")], []) == ["g* api x"]
    assert built_names([("markdown", "g* api x")], []) == []


def test_the_one_markdown_block_is_the_changelog_s_links():
    """The reader never runs a markdown block, so the only one is the
    changelog's link references, which hold no gh and would be refused as
    code the reader runs."""
    markdown = [shape for language, shape in BLOCKS if language == "markdown"]
    assert markdown == [CHANGELOG_LINKS]
    assert gh_uses(markdown) == ([], [])
    assert pinned([("bash", CHANGELOG_LINKS)], []) != ([], [], [], [])


def test_each_read_only_span_is_a_span_listed_once_with_no_gh():
    assert len(set(READ_ONLY_SPANS)) == len(READ_ONLY_SPANS) == 9
    assert [span in SPANS for span in READ_ONLY_SPANS] == [True] * 9
    assert gh_uses(READ_ONLY_SPANS) == ([], [])


@pytest.mark.parametrize("span", READ_ONLY_SPANS)
def test_each_read_only_span_needs_its_exemption(span):
    """Read as code the reader runs, each read-only span would fail a
    check, so the list holds no span it need not."""
    others = tuple(other for other in READ_ONLY_SPANS if other != span)
    assert pinned(BLOCKS, SPANS, others) != GUIDE
