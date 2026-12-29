"""release_check.matches pairs the items of two lists in any order.

matches is an equivalence: same-type scalars compare with ==, dicts by
their keys and the values under them, lists by pairing items. So when two
items both match a third they match each other, and taking the first item
that matches loses no pairing. Trying each order instead takes n! tries.
"""
from tests.github_answers import rc


def bounded(monkeypatch, limit):
    """Make rc.matches fail once called more than limit times, its own
    calls included, so a search through orders ends at once."""
    real = rc.matches
    calls = iter(range(limit))

    def counted(expected, actual):
        if next(calls, None) is None:
            raise AssertionError(f"matches was called over {limit} times")
        return real(expected, actual)
    monkeypatch.setattr(rc, "matches", counted)


def test_a_long_list_that_nearly_matches_is_refused_at_once(monkeypatch):
    """Eleven equal rules and one other: trying each order of the equal
    rules takes 11! tries before the last one fails."""
    same = [{"type": "deletion"}] * 11
    bounded(monkeypatch, 100)
    assert not rc.matches([*same, {"type": "update"}],
                          [*same, {"type": "deletion"}])


def test_a_long_list_in_another_order_matches(monkeypatch):
    rules = [{"type": "rule", "parameters": {"n": n}} for n in range(100)]
    bounded(monkeypatch, 25_000)
    assert rc.matches(rules, rules[::-1])


def test_equal_items_pair_whichever_comes_first():
    a, b = {"type": "a"}, {"type": "b"}
    assert rc.matches([a, a, b], [b, a, a])
    assert not rc.matches([a, a, b], [b, b, a])


def test_a_list_of_500_items_compares_without_recursing_per_item():
    """Only nesting recurses now, not each item."""
    assert rc.ruleset_differences({"bypass_actors": list(range(500))},
                                  {"bypass_actors": list(range(500))}) == []
