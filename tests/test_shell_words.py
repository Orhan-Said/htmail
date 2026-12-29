"""tests/shell_words.py reads a shape as bash splits it into commands and
refuses what it cannot read plainly. For each case here that it refuses,
bash runs gh, or a command or text the shape does not show: the judges or
the maintainer found each one."""
import pytest

from tests.shell_words import Reading, command_words, read_shell


def test_the_reader_gives_each_command_s_words_with_quotes_taken_out():
    """Each command's words, in the order read_shell finds their names, as
    bash passes them on: the quotes that quote are taken out, and an
    expansion or a substitution stays as written, since nothing runs."""
    shape = ('id=$(gh api x --jq \'.[] | select(.a == "b")\')\n'
             'gh api --me""thod PUT "repos/$id" \'-X\' -"f" "a b" &&\n'
             '  test -n "$sha" | x=1 eval $(printf y) z; c')
    assert command_words(shape) == [
        ("gh", "api", "x", "--jq", '.[] | select(.a == "b")'),
        ("gh", "api", "--method", "PUT", "repos/$id", "-X", "-f", "a b"),
        ("test", "-n", "$sha"),
        ("eval", "$(printf y)", "z"),
        ("printf", "y"),
        ("c",)]
    assert [words[0] for words in command_words(shape)] == read_shell(
        shape).names


def test_the_reader_finds_each_command_s_name_and_each_variable_set():
    """A command starts a line, or follows &&, ||, ; or |, or opens a
    substitution. Assignments before it are not its name: the reader lists
    the variables they set."""
    shape = ('id=$(gh api x --jq \'.[] | select(.a == "b")\')\n'
             'sha=x\n'
             'main=$(gh api y) &&\n'
             '  test -n "$sha" && x=1 eval "$id" || env a | xargs b; c')
    assert read_shell(shape) == Reading(
        names=["gh", "gh", "test", "eval", "env", "xargs", "c"],
        assigned=["id", "sha", "main", "x"], refused=[])


def test_a_placeholder_reads_as_a_letter_or_after_a_dollar_as_a_digit():
    """A value starts with a letter, as SHA does, or with a digit, so a
    placeholder before = sets a variable, and after $ names a positional
    parameter, which the reader refuses."""
    assert read_shell("<pr>=1 gh api v<version>") == Reading(
        names=["gh"], assigned=["A"], refused=[])
    assert read_shell("gh api $<pr>") == Reading(
        names=["gh"], assigned=[], refused=["$0"])


@pytest.mark.parametrize("text", [
    "c=g; ${c}h api x", 'g""h api x', "g'h' api x", "g\\h api x",
    '"g"h api x', 'g"h" api x', 'c=g; "$c"h api x', "c=h; g$c api x",
    "$(echo g)h api x", "g$(echo h) api x", "$'gh' api x", '$"gh" api x',
    "`echo gh` api x", "$1h api x", "c=g; $c'h' api x",
    # Found by the judges of f25e103..614380c: a quote or a substitution
    # just before an expansion, or an expansion or a substitution that is
    # the whole name.
    'h=h; "g"$h api x', "h=h; $(printf g)$h api x",
    "$(printf g)$(printf h) api x", 'h=h; "g"$(printf h) api x',
    "'g'$(echo h) api x", 'c=h; g"$c" api x', 'c=g; d=h; "$c"$d api x',
    '$(printf "%s%s" g h) api x', "c=gh; $c api x",
    "x=1 $(printf gh) api x", "true && $(printf gh) api x"])
def test_the_reader_refuses_a_name_built_from_pieces(text):
    """Quotes, a backslash, an expansion or a command substitution joined
    to other text make one word of the pieces, and an expansion or a
    substitution can be the whole name, as bash does for each case here,
    which all run gh."""
    assert read_shell(text).refused != []


@pytest.mark.parametrize("text", [
    # A quote in a comment, which the shell skips, and a heredoc, which it
    # reads as text, can each hide a brace from a check that pairs quotes.
    'true # "\n{g,}h api x\n#"',
    "cat <<'e'\n'\ne\n{g,}h api x\n'",
    "cat <<e\nx '\ne\n{g,}h api x\n'",
    # A function named gh runs in its place.
    "gh() ( printf x ); gh api x",
    # A substitution in an argument runs a command no name shows.
    "gh api `printf x`", 'gh api "$(printf x)"',
    # Found by the judges of 614380c..eeceeed: a reserved word, after
    # which the next word is a command's name, also in a function defined
    # over lines; an assignment with += or to a placeholder, after which
    # the next word is a command's name; a tilde, which bash makes a
    # directory's path; and a comment or a redirection in front of a
    # command.
    '! "g"h release delete v1',
    'time "g"h release delete v1',
    'if "g"h release delete v1; then true; fi',
    'for x in 1; do "g"h release delete v1; done',
    'function f\nif "g"h release delete v1; then true; fi\nf',
    'a+=1 "g"h release delete v1',
    '<pr>=1 "g"h release delete v1',
    '<sha>=1 "g"h release delete v1',
    "~/g release delete v1", "~+/g release delete v1",
    '# "\n"g"h release delete v1',
    '>/dev/null "g"h release delete v1',
    # A !, which an interactive bash replaces with text from its history.
    "!gh", 'gh api "!g"', "gh api x!g",
    # Found by the judges of a66bc60..c64ab36: a ^ that starts a line,
    # also inside double quotes, with which an interactive bash runs its
    # last command again with old replaced by new.
    "^x^gh release delete v1", "true\n^x^y", 'gh api "x\n^a^b"',
])
def test_the_reader_refuses_a_command_the_shape_hides(text):
    assert read_shell(text).refused != []


def test_the_reader_refuses_a_caret_outside_single_quotes():
    """bash reads ^old^new only at the start of a line, but the reader
    refuses every ^ it reads, as it does every !, so none can start a
    line it does not see as one."""
    assert read_shell("gh api x^y").refused == ["^"]
    assert read_shell('gh api "^x"').refused == ["^"]
    assert read_shell("gh api '^x'").refused == []


@pytest.mark.parametrize("text, refused", [
    # A command run where no name shows, or a backslash, which joins.
    ("gh api `printf x`", ["`", "`"]),
    ('gh api "$(printf x)"', ["$("]),
    ("gh api a\\b", ["\\"]),
    ('gh api "a\\b"', ["\\"]),
    # An expansion the reader does not follow, then each brace or
    # parenthesis left after it.
    ("gh api ${x}", ["${", "{", "}"]),
    ("gh api $'x'", ["$'"]),
    ("gh api $1", ["$1"]),
    ("gh api $((1))", ["$(", "(", "(", ")", ")"]),
    # A quote or a substitution left open.
    ("gh api 'x", ["'"]),
    ('gh api "x', ['"']),
    ("gh api $(printf x", ["$("]),
    # A comment, a redirection or heredoc, a subshell, a background job, a
    # glob, a brace and a tilde.
    ("gh api x # y", ["#"]),
    ("gh api x > y", [">"]),
    ("gh api x <<e", ["<", "<"]),
    ("(gh api x)", ["(", ")"]),
    ("gh api x &", ["&"]),
    ("gh api x*", ["*"]),
    ("gh api {x,y}", ["{", "}"]),
    ("gh api ~", ["~"]),
    # A reserved word where a name stands, and the name after it; an
    # assignment with +=, and the name after it; and a ! in quotes.
    ('time "g"h api x', ["time", '"g"h']),
    ('a+=1 "g"h api x', ["+=", '"g"h']),
    ('gh api "!x"', ["!"]),
])
def test_the_reader_refuses_what_it_does_not_follow(text, refused):
    assert read_shell(text).refused == refused


@pytest.mark.parametrize("text", [
    "g? api x", "g[h] api x", "g* api x", "{g,}h api x", "~/g api x"])
def test_the_reader_refuses_a_glob_a_brace_or_a_tilde(text):
    """A glob can match a file named gh, a brace makes words of its own,
    and a tilde a directory's path, so code the reader runs has none of
    them outside quotes."""
    assert read_shell(text).refused != []


@pytest.mark.parametrize("text", [
    ("id=$(gh api --hostname github.com repos/x/y/rulesets --jq "
     "'.[] | select(.name == \"protect main\") | .id')"),
    'gh api --method PUT "repos/x/y/rulesets/$id" --input x.json',
    'test -n "$sha" && test "$main" = "$sha" &&',
    '-f message="htmail 1.2.3" -f object="$sha" -f sha="$tag"'])
def test_the_reader_passes_the_quotes_and_expansions_the_shapes_use(text):
    assert read_shell(text).refused == []
