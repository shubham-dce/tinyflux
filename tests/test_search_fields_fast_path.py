"""Tests for Index._search_field_fast_path correctness.

Covers each fast-path operator (==, !=, <, <=, >, >=), None handling on
both the field-value side and the query rhs side, and the fallback to a
linear scan for non-relational operators (`.test()`, `.exists()`) or
missing field keys, none of which should populate the sorted cache.
"""

from tinyflux.index import Index
from tinyflux import FieldQuery


def test_search_field_eq_with_duplicates_uses_sorted_cache():
    """`==` returns every position sharing the matched value."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})
    index._insert_fields(2, {"temp": 59.1})
    index._insert_fields(3, {"temp": 59.1})

    rst = index.search(FieldQuery().temp == 59.1)

    assert rst.items == {2, 3}

    assert index._sorted_field_values["temp"] == [59.1, 59.1, 78.3]
    assert index._sorted_field_positions["temp"] == [2, 3, 0]
    assert index._none_field_positions["temp"] == {1}


def test_search_field_ne_includes_none_valued_points():
    """`!=` treats a None field value as unequal to any number."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})
    index._insert_fields(2, {"temp": 59.1})
    index._insert_fields(3, {"temp": 59.1})

    rst = index.search(FieldQuery().temp != 78.3)

    # Point 1 is included since None is never equal to 78.3.
    assert rst.items == {1, 2, 3}
    assert "temp" in index._sorted_field_values


def test_search_field_eq_none_rhs_matches_explicit_none():
    """`== None` matches only points with an explicit None field value."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})
    index._insert_fields(2, {"temp": None})

    rst = index.search(FieldQuery().temp == None)  # noqa: E711

    assert rst.items == {1, 2}
    assert index._none_field_positions["temp"] == {1, 2}


def test_search_field_ne_none_rhs_excludes_only_none():
    """`!= None` matches every point with a non-None field value."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})

    rst = index.search(FieldQuery().temp != None)  # noqa: E711

    assert rst.items == {0}
    assert "temp" in index._sorted_field_values


def test_search_field_relational_operators_correctness():
    """<, <=, >, >= all resolve to the expected positions."""
    index = Index()
    index._insert_fields(0, {"pop": 5000})
    index._insert_fields(1, {"pop": 30000000})
    index._insert_fields(2, {"pop": 1000})

    assert index.search(FieldQuery().pop < 5000).items == {2}
    assert index.search(FieldQuery().pop <= 5000).items == {0, 2}
    assert index.search(FieldQuery().pop > 5000).items == {1}
    assert index.search(FieldQuery().pop >= 5000).items == {0, 1}

    assert "pop" in index._sorted_field_values


def test_search_field_relational_rhs_none_returns_empty_without_cache():
    """<, >= (etc.) against a None rhs are empty and skip building the cache.

    None is not orderable relative to numbers, so there is nothing to
    binary-search for; short-circuiting also avoids needlessly sorting
    the field's values.
    """
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})

    assert index.search(FieldQuery().temp < None).items == set()
    assert index.search(FieldQuery().temp >= None).items == set()

    assert "temp" not in index._sorted_field_values


def test_search_field_missing_field_key_returns_empty():
    """Querying a field key that was never indexed returns no matches."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})

    rst = index.search(FieldQuery().nope == 5)

    assert rst.items == set()

    assert "nope" not in index._sorted_field_values


def test_search_field_test_function_fallback_bypasses_cache():
    """A `.test()` predicate uses the linear scan, not the sorted cache."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})
    index._insert_fields(2, {"temp": 59.1})
    index._insert_fields(3, {"temp": 59.1})

    rst = index.search(
        FieldQuery().temp.test(lambda v: v is not None and v > 50)
    )

    assert rst.items == {0, 2, 3}

    assert "temp" not in index._sorted_field_values


def test_search_field_exists_fallback_bypasses_cache():
    """`.exists()` uses the linear scan, not the sorted cache."""
    index = Index()
    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": None})
    index._insert_fields(2, {"temp": 59.1})
    index._insert_fields(3, {"temp": 59.1})

    rst = index.search(FieldQuery().temp.exists())

    assert rst.items == {0, 1, 2, 3}
    assert "temp" not in index._sorted_field_values
