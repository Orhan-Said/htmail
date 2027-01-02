"""The guide's code writes to GitHub only through the approved writes:
each gh command in its shapes that writes, or may once bash reads it,
is pinned, word for word."""
import re

import pytest

from tests.guide_rules import BLOCKS, SPANS
from tests.shell_words import command_words
from tests.test_guide_rules import GUIDE_VALUES, fill

# gh's flags that write: --method, --input, --field or --raw-field, also
# with =, and one-letter flags, alone or together, with -X, -f or -F.
WRITE = re.compile(r"--(method|input|field|raw-field)(=|$)|-[A-Za-z]*[XfF]")
# What may make a word into others once bash reads it: an expansion, a
# substitution or a backslash.
EXPANDED = ("$", "`", "\\")


def may_write(word):
    """Whether word, an argument of gh with its quotes taken out, is a
    flag with which gh writes, or may be one once bash reads it: any word
    that holds an expansion, a substitution or a backslash, since bash can
    start such a word with -, or split it into words, one of them a
    flag."""
    return (WRITE.match(word) is not None
            or any(mark in word for mark in EXPANDED))


# The gh commands that only read, by their words after gh, and gh
# alone, which prints its help. gh api writes only with a write flag.
# Any other gh command writes, whatever its flags: release create makes
# a release and a missing tag, release delete --cleanup-tag deletes the
# tag, and workflow run starts a run.
GH_READS = ((), ("pr", "view"), ("release", "list"), ("run", "list"))


def writes_by_name(words):
    """Whether the gh command words names writes whatever its flags: any
    but gh api and the reads in GH_READS, so a command named before its
    flags, too."""
    return words[1:2] != ("api",) and tuple(words[1:3]) not in GH_READS


def gh_writes(shapes):
    """The words of each gh command in shapes that writes, or may, each
    with its quotes taken out."""
    return [words for shape in shapes for words in command_words(shape)
            if words[0] == "gh" and (writes_by_name(words)
                                     or any(map(may_write, words[1:])))]


# The values the write check fills each shape with: the guide's own,
# and a SHA and a tag object that are hex, as real ones are, starting
# with f, so a flag a placeholder makes, such as -<sha>, reads as gh's
# -f. A version or a pull request number holds no f.
WRITE_VALUES = [GUIDE_VALUES,
                {**GUIDE_VALUES, "sha": "f" * 40, "object": "f" * 40}]

# The approved writes, each placeholder as in the shapes.
APPROVED_WRITES = [
    ("gh", "api", "--hostname", "github.com", "--method", "PUT",
     "repos/Orhan-Said/htmail/rulesets/$id", "--input",
     ".github/rulesets/protect-main.json"),
    ("gh", "api", "--hostname", "github.com", "--method", "PUT",
     "repos/Orhan-Said/htmail/immutable-releases"),
    ("gh", "api", "--hostname", "github.com", "--method", "PATCH",
     "repos/Orhan-Said/htmail", "-f",
     "security_and_analysis[secret_scanning][status]=enabled", "--jq",
     ".security_and_analysis.secret_scanning.status"),
    ("gh", "api", "--hostname", "github.com", "--method", "PUT",
     "repos/Orhan-Said/htmail/vulnerability-alerts"),
    ("gh", "api", "--hostname", "github.com", "--method", "PUT",
     "repos/Orhan-Said/htmail/private-vulnerability-reporting"),
    ("gh", "workflow", "run", "-R", "github.com/Orhan-Said/htmail",
     "release.yml", "--ref", "main", "-f", "sha=<sha>"),
    ("gh", "api", "--hostname", "github.com", "--method", "POST",
     "repos/Orhan-Said/htmail/git/tags", "-f", "tag=v<version>", "-f",
     "message=htmail <version>", "-f", "object=$sha", "-f", "type=commit",
     "--jq", ".sha"),
    ("gh", "api", "--hostname", "github.com", "--method", "POST",
     "repos/Orhan-Said/htmail/git/refs", "-f", "ref=refs/tags/v<version>",
     "-f", "sha=$tag"),
    # The give-up step's lookups only read, but their paths hold $name,
    # so the check counts them: each path is quoted and starts with
    # repos/, so bash neither splits it nor starts it with -.
    ("gh", "api", "--hostname", "github.com",
     "repos/Orhan-Said/htmail/git/ref/tags/$name", "--jq", ".ref"),
    ("gh", "api", "--hostname", "github.com",
     "repos/Orhan-Said/htmail/commits/refs/tags/$name", "--jq", ".sha"),
    ("gh", "api", "--hostname", "github.com", "--method", "POST",
     "repos/Orhan-Said/htmail/git/refs", "-f",
     "ref=refs/tags/$name-given-up", "-f", "sha=$sha"),
    ("gh", "release", "create"),
    ("gh", "release", "delete", "-R", "github.com/Orhan-Said/htmail",
     "v<version>", "--yes"),
]


def guide_writes(shapes, values):
    """gh_writes of shapes, each filled with values."""
    return gh_writes([fill(shape, **values) for shape in shapes])


@pytest.mark.parametrize("values", WRITE_VALUES)
def test_the_shapes_write_to_github_only_through_the_approved_writes(values):
    """gh api writes with --method, -X, -f, -F, --field, --raw-field or
    --input, and each gh command but api and the reads in GH_READS
    writes, whatever its flags. Only these gh commands in the shapes
    write, read as words, so in quotes too: the setup's five writes, the
    rehearsal's start, which names its commit, the tag step's tag object
    and tag, the tag that gives a version up, the release the workflow
    makes, which the guide names, and the delete of a release that has
    no files. The give-up step's two lookups of its version's tag are
    listed too: they only read, but their quoted paths hold an expansion.
    Only the api writes and those lookups hold an expansion, in quotes,
    so no other argument of gh can become a flag. The check runs with
    each set of WRITE_VALUES."""
    shapes = [shape for _, shape in BLOCKS] + SPANS
    assert guide_writes(shapes, values) == [
        tuple(fill(word, **values) for word in words)
        for words in APPROVED_WRITES]


@pytest.mark.parametrize("shape", [
    # Found by the judges of 46ee7f2..f7d52c4: a flag a placeholder makes.
    # A SHA is hex, so a real one can start with f, and -<sha> is then
    # gh's -f, though -SHA is no flag.
    "gh api --hostname github.com repos/Orhan-Said/htmail/x -<sha>=1",
    "gh api --hostname github.com repos/Orhan-Said/htmail/x -<object>",
    "gh api --hostname github.com repos/Orhan-Said/htmail/x -R<sha>",
])
def test_the_write_check_finds_a_flag_a_placeholder_makes(shape):
    assert any(guide_writes([shape], values) for values in WRITE_VALUES)


@pytest.mark.parametrize("text", [
    # Found by the judges of a66bc60..c64ab36: a write flag in quotes, or
    # one a variable holds.
    "gh api --hostname github.com '-X' DELETE repos/Orhan-Said/htmail/x",
    'gh api --hostname github.com "-X" DELETE repos/Orhan-Said/htmail/x',
    'gh api --hostname github.com --me""thod DELETE repos/Orhan-Said/htmail/x',
    "gh api --hostname github.com '-f' a=1 repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com -'F' a=1 repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com --input'=x.json' repos/Orhan-Said/htmail/x",
    "sha=-X; gh api --hostname github.com $sha DELETE repos/Orhan-Said/x",
    'gh api --hostname github.com "$sha" DELETE repos/Orhan-Said/htmail/x',
    "gh api --hostname github.com -$x repos/Orhan-Said/htmail/x",
    "gh api --hostname github.com $(printf -- -X) DELETE repos/Orhan-Said/x",
    "gh api --hostname github.com \\-X DELETE repos/Orhan-Said/htmail/x",
    # An expansion out of quotes, which bash splits into words.
    "gh api --hostname github.com repos/Orhan-Said/htmail/$x",
    "gh api --hostname github.com repos/Orhan-Said/htmail/`printf x`",
])
def test_the_write_check_finds_a_flag_in_quotes_or_in_a_variable(text):
    assert len(gh_writes([text])) == 1


def test_the_write_check_reads_words_not_text():
    """A jq filter that holds -X, or gh's -R, is no write flag, and gh's
    reads and gh alone, which prints its help, write nothing."""
    assert gh_writes([
        ("gh api --hostname github.com repos/Orhan-Said/htmail/x "
         "--jq '.a + \" -X\"'"),
        "gh release list -R github.com/Orhan-Said/htmail",
        "gh pr view -R github.com/Orhan-Said/htmail 1 --json state",
        "gh run list -R github.com/Orhan-Said/htmail --limit 1",
        "gh"]) == []


@pytest.mark.parametrize("text", [
    # Found by the judges of 46ee7f2..f7d52c4: gh commands that write
    # with no write flag. release delete --cleanup-tag deletes the tag
    # too, and release create makes a missing tag.
    ("gh release delete -R github.com/Orhan-Said/htmail v1 --cleanup-tag "
     "--yes"),
    "gh release create -R github.com/Orhan-Said/htmail v1 --notes x",
    "gh workflow run -R github.com/Orhan-Said/htmail tests.yml --ref main",
    "gh release upload -R github.com/Orhan-Said/htmail v1 x.whl",
    "gh release edit -R github.com/Orhan-Said/htmail v1 --draft",
    "gh pr merge -R github.com/Orhan-Said/htmail 1",
    "gh repo delete Orhan-Said/htmail --yes",
    "gh -R github.com/Orhan-Said/htmail release delete v1",
])
def test_the_write_check_finds_a_gh_command_that_writes_with_no_flag(text):
    assert len(gh_writes([text])) == 1
