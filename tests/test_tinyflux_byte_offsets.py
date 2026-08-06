"""End-to-end tests for the byte-offset table through the TinyFlux facade.

Covers the feature from the outside: that opening an existing database
builds the offset table alongside the index, that get()/search()/
select() return correct results via it (with I/O-cost assertions
proving it's true random access, not a disguised full scan), and that
it stays correct across remove/update/insert and auto_index=False.
"""

import os
import shutil

from tinyflux import FieldQuery, Point, TagQuery, TimeQuery, TinyFlux
from datetime import datetime, timedelta, timezone


class _CountingHandle:
    """File handle wrapper that counts seek()/readline() calls.

    Lets a test assert directly on I/O cost (e.g. "exactly one seek"),
    rather than only on the returned data being correct.
    """

    def __init__(self, real_handle):
        self._real_handle = real_handle
        self.seek_calls = 0
        self.readline_calls = 0

    def seek(self, *args, **kwargs):
        self.seek_calls += 1
        return self._real_handle.seek(*args, **kwargs)

    def readline(self, *args, **kwargs):
        self.readline_calls += 1
        return self._real_handle.readline(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._real_handle, name)


def _make_points(n, start=None):
    """Build n Points, each addressable by a unique 'idx' tag."""
    start = start or datetime(2020, 1, 1, tzinfo=timezone.utc)

    return [
        Point(
            time=start + timedelta(seconds=i),
            measurement="m",
            tags={"idx": str(i)},
            fields={"value": float(i)},
        )
        for i in range(n)
    ]


def test_reindex_on_open_builds_storage_offset_table(tmpdir):
    """Test reopening an existing database builds a valid, complete offset table."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(20))
    db.close()

    # Reopening triggers an automatic reindex (auto_index=True default).
    db2 = TinyFlux(path)
    assert db2._index.valid is True
    assert db2._storage._byte_offset_table.valid is True
    assert len(db2._storage._byte_offset_table) == 20
    db2.close()


def test_auto_index_false_offsets_not_built_automatically(tmpdir):
    """Test auto_index=False also skips building the offset table on open."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(10))
    db.close()

    db2 = TinyFlux(path, auto_index=False)
    assert db2._index.valid is False
    assert db2._storage._byte_offset_table.valid is False

    # A read still works correctly -- just via the fallback scan.
    results = db2.search(TagQuery().idx == "5")
    assert len(results) == 1
    assert results[0].tags["idx"] == "5"

    db2.close()


def test_auto_index_false_manual_reindex_builds_both(tmpdir):
    """Test an explicit reindex() call builds both the index and the offset table."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(10))
    db.close()

    db2 = TinyFlux(path, auto_index=False)
    assert db2._storage._byte_offset_table.valid is False

    db2.reindex()

    assert db2._index.valid is True
    assert db2._storage._byte_offset_table.valid is True
    assert len(db2._storage._byte_offset_table) == 10

    db2.close()


def test_get_returns_correct_point_via_offsets(tmpdir):
    """Test get() returns the correct point when the offset table is valid."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(50))
    db.close()

    db2 = TinyFlux(path)  # auto_index=True: reindexes on open.
    assert db2._storage._byte_offset_table.valid is True

    result = db2.get(TagQuery().idx == "37")

    assert result is not None
    assert result.tags["idx"] == "37"

    db2.close()


def test_search_returns_correct_points_via_offsets(tmpdir):
    """Test search() returns the correct points when the offset table is valid."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(50))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    results = db2.search(FieldQuery().value >= 45.0)

    assert sorted(int(p.tags["idx"]) for p in results) == [45, 46, 47, 48, 49]

    db2.close()


def test_select_returns_correct_values_via_offsets(tmpdir):
    """Test select() returns the correct values when the offset table is valid."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(50))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    values = db2.select("tags.idx", FieldQuery().value >= 45.0)

    assert sorted(int(v) for v in values) == [45, 46, 47, 48, 49]

    db2.close()


def test_get_late_match_is_true_random_access(tmpdir):
    """Test get() for the last of many rows costs a seek, not a scan through the rest.

    This is the core scenario the feature targets: fetching a match
    near the end of a large file shouldn't require reading through
    almost every row before it.
    """
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(5000))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    counting_handle = _CountingHandle(db2._storage._handle)
    db2._storage._handle = counting_handle

    result = db2.get(TagQuery().idx == "4999")

    assert result is not None
    assert result.tags["idx"] == "4999"
    # One seek to the matching row (plus at most one extra readline to
    # parse it), regardless of it being the last of 5000 rows.
    assert counting_handle.seek_calls <= 2
    assert counting_handle.readline_calls <= 2

    db2._storage._handle = counting_handle._real_handle
    db2.close()


def test_search_scattered_matches_seek_count_bounded_by_match_count(tmpdir):
    """Test search() I/O cost scales with the number of matches, not the file size."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(5000))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    counting_handle = _CountingHandle(db2._storage._handle)
    db2._storage._handle = counting_handle

    # Exactly 3 points match: idx 10, 2500, 4999.
    q = (
        (TagQuery().idx == "10")
        | (TagQuery().idx == "2500")
        | (TagQuery().idx == "4999")
    )
    results = db2.search(q)

    assert sorted(int(p.tags["idx"]) for p in results) == [10, 2500, 4999]
    # Bounded by the match count, not the 5000-row file size.
    assert counting_handle.seek_calls <= 3
    assert counting_handle.readline_calls <= 6

    db2._storage._handle = counting_handle._real_handle
    db2.close()


def test_results_identical_with_and_without_offset_table(tmpdir):
    """Test get()/search()/select() return identical results whether or not the offset table is valid."""
    path_a = os.path.join(tmpdir, "a.csv")
    path_b = os.path.join(tmpdir, "b.csv")
    points = _make_points(200)

    # Write identical pre-existing data to both files first. Opening a
    # *fresh, empty* file always starts with a trivially valid index/
    # offset table regardless of auto_index (mirroring
    # Index(valid=self._storage._initially_empty)), so the meaningful
    # with/without-offsets comparison requires reopening over
    # pre-existing data instead.
    seed_db = TinyFlux(path_a)
    seed_db.insert_multiple(points)
    seed_db.close()

    shutil.copy(path_a, path_b)

    db_a = TinyFlux(path_a)  # auto_index=True -> reindexes on open.
    db_b = TinyFlux(path_b, auto_index=False)  # offsets stay unbuilt.

    assert db_a._storage._byte_offset_table.valid is True
    assert db_b._storage._byte_offset_table.valid is False

    queries = [
        TagQuery().idx == "150",
        FieldQuery().value >= 190.0,
        FieldQuery().value < 5.0,
        TimeQuery() >= points[100].time,
    ]

    for q in queries:
        got_a = db_a.get(q)
        got_b = db_b.get(q)
        assert (got_a is None) == (got_b is None)
        if got_a is not None:
            assert got_a.tags["idx"] == got_b.tags["idx"]

        search_a = sorted(int(p.tags["idx"]) for p in db_a.search(q))
        search_b = sorted(int(p.tags["idx"]) for p in db_b.search(q))
        assert search_a == search_b

        select_a = sorted(int(v) for v in db_a.select("tags.idx", q))
        select_b = sorted(int(v) for v in db_b.select("tags.idx", q))
        assert select_a == select_b

    db_a.close()
    db_b.close()


def test_get_search_correct_after_remove(tmpdir):
    """Test get()/search() are still correct after a remove() rebuilds the offset table."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(100))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    removed = db2.remove(FieldQuery().value < 50.0)
    assert removed == 50

    # After the rewrite, remaining data must be correct and complete.
    remaining = sorted(
        int(p.tags["idx"]) for p in db2.search(FieldQuery().value >= 0)
    )
    assert remaining == list(range(50, 100))

    # A point that should no longer exist.
    assert db2.get(TagQuery().idx == "10") is None

    # A point that should still exist, fetched via the (rebuilt) offsets.
    got = db2.get(TagQuery().idx == "99")
    assert got is not None
    assert got.tags["idx"] == "99"

    db2.close()


def test_get_search_correct_after_update(tmpdir):
    """Test get() is still correct after an update() rebuilds the offset table."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(100))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    updated = db2.update(
        TagQuery().idx == "77", tags={"idx": "77", "updated": "yes"}
    )
    assert updated == 1

    got = db2.get(TagQuery().idx == "77")
    assert got is not None
    assert got.tags.get("updated") == "yes"

    # Everything else is untouched.
    got_other = db2.get(TagQuery().idx == "3")
    assert got_other is not None
    assert "updated" not in got_other.tags

    db2.close()


def test_insert_after_reindex_is_immediately_queryable(tmpdir):
    """Test a point inserted after reindex() is immediately gettable via the (extended) offset table."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(30))
    db.reindex()
    assert db._storage._byte_offset_table.valid is True

    db.insert(
        Point(
            time=datetime(2021, 1, 1, tzinfo=timezone.utc),
            measurement="m",
            tags={"idx": "new"},
            fields={"value": 999.0},
        )
    )

    got = db.get(TagQuery().idx == "new")
    assert got is not None
    assert got.fields["value"] == 999.0

    db.close()


def test_search_unsorted_preserves_storage_position_order(tmpdir):
    """Test search(sorted=False) still returns results in storage order via the offset table."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    points = _make_points(50)
    db.insert_multiple(points)
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    results = db2.search(FieldQuery().value >= 10.0, sorted=False)
    indices = [int(p.tags["idx"]) for p in results]

    assert indices == sorted(indices)

    db2.close()


def test_query_matching_all_points_falls_back_correctly(tmpdir):
    """Test a query matching every point still gives correct results (the non-indexed-style full-scan path)."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert_multiple(_make_points(20))
    db.close()

    db2 = TinyFlux(path)
    assert db2._storage._byte_offset_table.valid is True

    results = db2.search(FieldQuery().value >= 0.0)
    assert len(results) == 20

    got = db2.get(FieldQuery().value >= 0.0)
    assert got is not None

    db2.close()
