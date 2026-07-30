"""Tests for the Index sorted-field fast-path cache lifecycle.

Covers `Index._sorted_field_values`/`_sorted_field_positions`/
`_none_field_positions`: that they start empty, are invalidated on
insert, are (re)built correctly by `_ensure_field_sorted`, and are
cleared on `_reset`/`build`.
"""

from tinyflux import Point
from tinyflux.index import Index


def test_new_index_hash_empty_sorted_field_cache():
    """A freshly-constructed Index has empty sorted-field caches."""
    index = Index()

    assert isinstance(index._sorted_field_values, dict)
    assert not index._sorted_field_values

    assert isinstance(index._sorted_field_positions, dict)
    assert not index._sorted_field_positions

    assert isinstance(index._none_field_positions, dict)
    assert not index._none_field_positions


def test_insert_fields_invalidates_sorted_cache():
    """Inserting a value for a field key drops only that key's cache."""
    index = Index()

    index._fields["temp"] = [(0, 70.0)]
    index._fields["pop"] = [(2, 5000)]
    index._sorted_field_values = {"temp": [70.0], "pop": [5000]}
    index._sorted_field_positions = {"temp": [0], "pop": [2]}
    index._none_field_positions = {"temp": set(), "pop": set()}

    index._insert_fields(1, {"temp": 71.0})  # invalidate the cache on insert

    assert index._fields["temp"] == [
        (0, 70.0),
        (1, 71.0),
    ]  # unsorted source of truth

    assert "temp" not in index._sorted_field_values
    assert "temp" not in index._sorted_field_positions
    assert "temp" not in index._none_field_positions

    assert index._sorted_field_positions["pop"] == [2]
    assert "pop" in index._sorted_field_values
    assert "pop" in index._none_field_positions


def test_insert_fields_new_field_key_no_stale_cache():
    """Inserting a brand-new field key leaves no cache entry for it."""
    index = Index()

    index._insert_fields(0, {"brand_new": 12.5})

    assert "brand_new" not in index._sorted_field_values
    assert "brand_new" not in index._sorted_field_positions
    assert "brand_new" not in index._none_field_positions


def test_ensure_field_sorted_builds_cache_from_unsorted_source():
    """The sorted cache is derived correctly from the unsorted _fields."""
    index = Index()

    index._fields["temp"] = [
        (0, 78.3),
        (1, 59.1),
        (2, 59.1),
        (3, None),
    ]

    index._ensure_field_sorted("temp")

    assert index._sorted_field_values["temp"] == [59.1, 59.1, 78.3]
    assert index._sorted_field_positions["temp"] == [1, 2, 0]

    assert index._none_field_positions["temp"] == {3}


def test_ensure_field_sorted_is_idempotent():
    """A second call reuses the cached list instead of rebuilding it."""
    index = Index()
    index._fields["temp"] = [(0, 70.0), (1, 71.0)]

    index._ensure_field_sorted("temp")
    first_values = index._sorted_field_values["temp"]

    index._fields["temp"].append((2, 999.0))
    index._ensure_field_sorted("temp")

    assert index._sorted_field_values["temp"] is first_values
    assert index._sorted_field_values["temp"] == [70.0, 71.0]


def test_ensure_field_sorted_missing_field_key():
    """Building the cache for an unknown field key yields empty entries."""
    index = Index()

    index._ensure_field_sorted("does_not_exist")

    assert index._sorted_field_values["does_not_exist"] == []
    assert index._sorted_field_positions["does_not_exist"] == []
    assert index._none_field_positions["does_not_exist"] == set()


def test_reset_clears_sorted_field_cache():
    """`_reset` (and `build`, which calls it) clears the sorted cache."""
    index = Index()
    index._fields["temp"] = [(0, 70.0)]
    index._ensure_field_sorted("temp")
    assert "temp" in index._sorted_field_values

    index._reset()

    assert index._sorted_field_values == {}
    assert index._sorted_field_positions == {}
    assert index._none_field_positions == {}

    index._fields["temp"] = [(0, 70.0)]
    index._ensure_field_sorted("temp")
    index.build([Point(fields={"temp": 71.0})])  # calls _reset() internally

    assert index._sorted_field_values == {}
    assert index._sorted_field_positions == {}
    assert index._none_field_positions == {}
