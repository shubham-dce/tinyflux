"""Tests for sorted-field cache invalidation on remove/update.

Covers `Index._remove_fields`/`_update_fields` dropping the entire
sorted-field fast-path cache (not just the touched keys), and an
end-to-end regression check that querying after a remove/update
reflects the shifted storage positions rather than a stale cache.
"""

from tinyflux.index import Index
from tinyflux import Point, FieldQuery, TinyFlux
from tinyflux.storages import MemoryStorage


def test_remove_fields_clears_entire_sorted_cache_including_untouched_keys():
    """Removing items drops the sorted cache for every field key."""
    index = Index()
    index._fields["temp"] = [(0, 100.0), (1, 59.1)]
    index._fields["pop"] = [(2, 5000)]
    index._ensure_field_sorted("temp")
    index._ensure_field_sorted("pop")
    assert "temp" in index._sorted_field_values
    assert "pop" in index._sorted_field_values

    index._remove_fields({1})

    assert index._sorted_field_values == {}
    assert index._sorted_field_positions == {}
    assert index._none_field_positions == {}


def test_update_fields_clears_entire_sorted_cache():
    """Updating items drops the sorted cache for every field key."""
    index = Index()
    index._fields["temp"] = [(0, 100.0), (2, 1.0)]
    index._fields["pop"] = [(3, 5000)]
    index._ensure_field_sorted("temp")
    index._ensure_field_sorted("pop")
    assert "temp" in index._sorted_field_values
    assert "pop" in index._sorted_field_values

    index._update_fields({2: 1, 3: 2})

    assert index._sorted_field_values == {}
    assert index._sorted_field_positions == {}
    assert index._none_field_positions == {}


def test_index_remove_then_query_rebuilds_correctly():
    """A query after remove/update rebuilds the cache with fresh positions."""
    index = Index()
    index.build(
        [
            Point(fields={"temp": 100.0}),
            Point(fields={"temp": 59.1}),
            Point(fields={"temp": 1.0}),
            Point(fields={"temp": -50.0}),
        ]
    )

    warm = index.search(FieldQuery().temp >= 59.1)
    assert warm.items == {0, 1}

    index.remove({1})
    index.update({2: 1, 3: 2})

    rst = index.search(FieldQuery().temp >= 59.1)
    assert rst.items == {0}


def test_database_remove_regression_stale_position_reuse():
    """Removing a point via TinyFlux.remove does not reuse stale positions.

    Guards against the fast-path cache surviving a remove and returning
    matches keyed to storage positions that have since shifted.
    """
    db = TinyFlux(storage=MemoryStorage)
    db.insert_multiple(
        [
            Point(fields={"temp": 100.0}),
            Point(fields={"temp": 59.1}),
            Point(fields={"temp": 1.0}),
            Point(fields={"temp": -50.0}),
        ]
    )

    warm = db.search(FieldQuery().temp >= 59.1)
    assert sorted(p.fields["temp"] for p in warm) == [59.1, 100.0]

    db.remove(FieldQuery().temp == 59.1)

    result = db.search(FieldQuery().temp >= 59.1)
    assert sorted(p.fields["temp"] for p in result) == [100.0]
