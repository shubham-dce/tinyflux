"""Tests for CSVStorage's byte-offset table integration.

Covers the offset table's lifecycle as driven by CSVStorage itself:
when it starts (in)valid, how append()/reindex_positions()/_write()/
the temp-storage swap keep it in sync (or correctly invalidate it),
and that get_items_by_positions() actually uses it for random access
once it's valid.
"""

import csv
import os

import pytest

from tinyflux.byte_offset_table import ByteOffsetTable
from tinyflux.storages import CSVStorage, Storage


def _write_rows_directly(path, rows):
    """Write rows straight to disk with a plain csv.writer, bypassing CSVStorage."""
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)


def _sample_rows(n):
    # Build sample data with n rows
    return [[str(i), f"m{i}", f"v={i}"] for i in range(n)]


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


class _ListStorage(Storage):
    """Minimal Storage subclass with no byte-offset table of its own.

    Used to verify the base Storage class's default implementations of
    get_items_by_positions() (a full scan) and reindex_positions() (a
    no-op) still work correctly for a storage type that doesn't
    override them -- i.e. that the byte-offset table feature is purely
    additive for CSVStorage and doesn't break backward compatibility
    for other Storage implementations.
    """

    def __init__(self):
        super().__init__()
        self._initially_empty = True
        self._data = []

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def append(self, items, temporary=False):
        self._data.extend(items)

    def read(self):
        return list(self._data)

    def reset(self):
        self._data = []

    def _deserialize_measurement(self, item):
        return item

    def _deserialize_timestamp(self, item):
        return item

    def _deserialize_storage_item(self, item):
        return item

    def _serialize_point(self, point, *args, **kwargs):
        return point

    def _swap_temp_with_primary(self):
        pass

    def _write(self, items):
        self._data = list(items)


def test_storage_default_reindex_positions_is_harmless_no_op():
    """Test the base Storage.reindex_positions() default is a no-op."""
    storage = _ListStorage()
    storage.append(["a", "b", "c"])

    storage.reindex_positions()  # Must not raise.


def test_storage_default_get_items_by_positions_works_unmodified():
    """Test the base get_items_by_positions() (a full scan) still returns correct results."""
    storage = _ListStorage()
    storage.append(["a", "b", "c", "d", "e"])

    results = list(storage.get_items_by_positions([3, 1]))

    assert results == [(1, "b"), (3, "d")]


def test_csv_storage_offset_table_starts_invalid(tmpdir):
    """Test opening a brand-new, empty file yields a valid, empty table.

    This is a special case, not a contradiction of the "starts
    invalid" tests below: an empty file's table is built eagerly (see
    CSVStorage.__init__), since TinyFlux never calls reindex() for an
    initially-empty storage.
    """
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_offset_table_starts_invalid_for_nonempty_file(tmpdir):
    """Test opening a file with pre-existing data starts with an invalid table.

    It's populated later, by reindex_positions() or iter_for_reindex()
    (normally driven by TinyFlux's auto_index reindex on open).
    """
    path = os.path.join(tmpdir, "test.csv")
    _write_rows_directly(path, _sample_rows(3))
    storage = CSVStorage(path)

    assert storage._byte_offset_table.valid is False
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_reindex_positions_on_empty_file(tmpdir):
    """Test reindex_positions() on an empty file yields a valid, empty table."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)

    storage.reindex_positions()

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_reindex_positions_on_preexisting_data(tmpdir):
    """Test reindex_positions() builds offsets that read back the original rows correctly."""
    path = os.path.join(tmpdir, "test.csv")
    rows = _sample_rows(30)
    _write_rows_directly(path, rows)

    storage = CSVStorage(path)
    storage.reindex_positions()

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 30

    results = list(storage.get_items_by_positions(range(30)))
    assert [row for _, row in results] == rows

    storage.close()


def test_csv_storage_reindex_positions_is_idempotent(tmpdir):
    """Test calling reindex_positions() twice in a row is safe and gives the same result."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows_directly(path, _sample_rows(5))

    storage = CSVStorage(path)
    storage.reindex_positions()
    first_len = len(storage._byte_offset_table)

    storage.reindex_positions()

    assert len(storage._byte_offset_table) == first_len == 5

    storage.close()


def test_csv_storage_reindex_positions_honors_csv_kwargs(tmpdir):
    """Test reindex_positions() respects custom CSV dialect kwargs (e.g. delimiter)."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [["a", "b"], ["c", "d"]]

    with open(path, "w", newline="") as f:
        csv.writer(f, delimiter="|").writerows(rows)

    storage = CSVStorage(path, delimiter="|")
    storage.reindex_positions()

    results = list(storage.get_items_by_positions([0, 1]))
    assert [row for _, row in results] == rows

    storage.close()


def test_csv_storage_get_items_by_positions_falls_back_when_not_indexed(
    tmpdir,
):
    """Test get_items_by_positions() still returns correct results via a full scan when the table isn't valid."""
    path = os.path.join(tmpdir, "test.csv")
    rows = _sample_rows(10)
    _write_rows_directly(path, rows)

    storage = CSVStorage(path)
    assert storage._byte_offset_table.valid is False

    results = list(storage.get_items_by_positions([7, 2]))

    assert results == [(2, rows[2]), (7, rows[7])]

    storage.close()


def test_csv_storage_get_items_by_positions_is_true_random_access(tmpdir):
    """Test get_items_by_positions() performs O(1) seeks once the table is valid, not a full scan."""
    path = os.path.join(tmpdir, "test.csv")
    rows = _sample_rows(3000)
    _write_rows_directly(path, rows)

    storage = CSVStorage(path)
    storage.reindex_positions()

    counting_handle = _CountingHandle(storage._handle)
    storage._handle = counting_handle

    results = list(storage.get_items_by_positions([2999]))

    assert results == [(2999, rows[2999])]
    assert counting_handle.seek_calls == 1
    assert counting_handle.readline_calls <= 2

    storage._handle = counting_handle._real_handle
    storage.close()


def test_csv_storage_append_extends_valid_offset_table(tmpdir):
    """Test append() extends an already-valid offset table with the new rows' offsets."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append([["0", "m0", "v=0"], ["1", "m1", "v=1"]])
    storage.reindex_positions()
    assert len(storage._byte_offset_table) == 2

    storage.append([["2", "m2", "v=2"], ["3", "m3", "v=3"]])

    assert len(storage._byte_offset_table) == 4
    results = list(storage.get_items_by_positions([2, 3]))
    assert results == [(2, ["2", "m2", "v=2"]), (3, ["3", "m3", "v=3"])]

    storage.close()


def test_csv_storage_append_matches_a_fresh_rebuild(tmpdir):
    """Test offsets accumulated incrementally via append() exactly match a fresh full rebuild."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.reindex_positions()

    for i in range(20):
        storage.append([[str(i), f"m{i}", f"v={i}"]])

    incremental_offsets = list(storage._byte_offset_table._offsets)

    fresh_table = ByteOffsetTable()
    fresh_table.build(storage._handle, **storage.kwargs)
    fresh_offsets = list(fresh_table._offsets)

    assert incremental_offsets == fresh_offsets

    storage.close()


def test_csv_storage_append_is_no_op_for_offsets_when_not_indexed(tmpdir):
    """Test append() leaves an already-invalid offset table invalid, not partially updated."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows_directly(path, _sample_rows(2))
    storage = CSVStorage(path)

    storage.append([["0", "m0", "v=0"]])

    assert storage._byte_offset_table.valid is False
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_append_temporary_extends_temp_offset_table(tmpdir):
    """Test a temporary append() extends only the temp table, leaving the primary table untouched."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append([["0", "m0", "v=0"], ["1", "m1", "v=1"]])
    storage.reindex_positions()

    storage._init_temp_storage()
    assert storage._temp_byte_offset_table is not None
    assert storage._temp_byte_offset_table.valid is True
    assert len(storage._temp_byte_offset_table) == 0

    storage.append([["0", "m0", "v=0"]], temporary=True)

    # The primary table is untouched by a temporary append.
    assert len(storage._byte_offset_table) == 2
    assert len(storage._temp_byte_offset_table) == 1

    storage._cleanup_temp_storage()
    storage.close()


def test_csv_storage_append_raises_if_temporary_without_init(tmpdir):
    """Test a temporary append() without _init_temp_storage() first raises IOError."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)

    with pytest.raises(IOError):
        storage.append([["0", "m0", "v=0"]], temporary=True)

    storage.close()


def test_csv_storage_append_failure_invalidates_offset_table(tmpdir):
    """Test a failed append() (simulated disk failure) invalidates the offset table."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append([["0", "m0", "v=0"]])
    storage.reindex_positions()
    assert storage._byte_offset_table.valid is True

    original_fsync = os.fsync

    def _failing_fsync(fd):
        raise OSError("simulated disk failure")

    os.fsync = _failing_fsync  # type: ignore[assignment]
    try:
        with pytest.raises(OSError):
            storage.append([["1", "m1", "v=1"]])
    finally:
        os.fsync = original_fsync  # type: ignore[assignment]

    assert storage._byte_offset_table.valid is False
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_rewrite_via_temp_swap_rebuilds_offsets(tmpdir):
    """Test a full rewrite via temp-storage swap (e.g. a remove) ends with a valid, correct table."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    original_rows = _sample_rows(10)
    storage.append(original_rows)
    storage.reindex_positions()
    assert len(storage._byte_offset_table) == 10

    # Simulate removing every other row.
    surviving_rows = [row for i, row in enumerate(original_rows) if i % 2 == 0]

    storage._init_temp_storage()
    for row in surviving_rows:
        storage.append([row], temporary=True)
    storage._swap_temp_with_primary()
    storage._cleanup_temp_storage()

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == len(surviving_rows)

    results = list(storage.get_items_by_positions(range(len(surviving_rows))))
    assert [row for _, row in results] == surviving_rows

    storage.close()


def test_csv_storage_rewrite_offsets_valid_even_if_primary_was_not(tmpdir):
    """Test a temp-storage swap can make the table valid even if the primary's was invalid beforehand."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows_directly(path, _sample_rows(2))
    storage = CSVStorage(path)
    assert storage._byte_offset_table.valid is False

    rows = _sample_rows(6)
    storage._init_temp_storage()
    for row in rows:
        storage.append([row], temporary=True)
    storage._swap_temp_with_primary()
    storage._cleanup_temp_storage()

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 6

    storage.close()


def test_csv_storage_cleanup_temp_storage_clears_temp_offset_table(tmpdir):
    """Test _cleanup_temp_storage() discards the temp offset table."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage._init_temp_storage()
    assert storage._temp_byte_offset_table is not None

    storage._cleanup_temp_storage()

    assert storage._temp_byte_offset_table is None

    storage.close()


def test_csv_storage_swap_without_init_is_a_no_op(tmpdir):
    """Test _swap_temp_with_primary() without temp storage initialized leaves the primary table untouched."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append([["0", "m0", "v=0"]])
    storage.reindex_positions()

    storage._swap_temp_with_primary()

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 1

    storage.close()


def test_csv_storage_swap_failure_invalidates_primary_offsets(tmpdir):
    """Test a failed swap (simulated disk failure during copy) invalidates the primary table."""
    import shutil

    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append([["0", "m0", "v=0"]])
    storage.reindex_positions()
    assert storage._byte_offset_table.valid is True

    storage._init_temp_storage()
    storage.append([["0", "m0", "v=0"]], temporary=True)

    original_copy = shutil.copy

    def _failing_copy(*args, **kwargs):
        raise OSError("simulated disk failure")

    shutil.copy = _failing_copy  # type: ignore[assignment]
    try:
        with pytest.raises(OSError):
            storage._swap_temp_with_primary()
    finally:
        shutil.copy = original_copy  # type: ignore[assignment]

    assert storage._byte_offset_table.valid is False

    storage._cleanup_temp_storage()
    # The primary handle was closed before the failed copy; reopen it
    # by hand so close() at the end of the test doesn't itself error.
    storage._handle = open(path, mode="r+", newline="")
    storage.close()


def test_csv_storage_reset_yields_valid_empty_offset_table(tmpdir):
    """Test reset() leaves the offset table valid and empty, matching the now-empty file."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append(_sample_rows(5))
    storage.reindex_positions()
    assert len(storage._byte_offset_table) == 5

    storage.reset()

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_write_with_items_rebuilds_offsets(tmpdir):
    """Test _write() with data rebuilds the offset table to match the newly written rows."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    rows = _sample_rows(8)

    storage._write(rows)

    assert storage._byte_offset_table.valid is True
    assert len(storage._byte_offset_table) == 8

    results = list(storage.get_items_by_positions(range(8)))
    assert [row for _, row in results] == rows

    storage.close()


def test_csv_storage_write_only_mode_invalidates_instead_of_reading(tmpdir):
    """Test _write() in a write-only mode invalidates the table instead of trying to read it back."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows_directly(path, _sample_rows(3))

    storage = CSVStorage(path, access_mode="w")

    storage._write([])  # Must not raise.

    assert storage._byte_offset_table.valid is False
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_write_failure_invalidates_offset_table(tmpdir):
    """Test a failed _write() (simulated disk failure) invalidates the offset table."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append(_sample_rows(3))
    storage.reindex_positions()
    assert storage._byte_offset_table.valid is True

    original_fsync = os.fsync

    def _failing_fsync(fd):
        raise OSError("simulated disk failure")

    os.fsync = _failing_fsync  # type: ignore[assignment]
    try:
        with pytest.raises(OSError):
            storage._write(_sample_rows(5))
    finally:
        os.fsync = original_fsync  # type: ignore[assignment]

    assert storage._byte_offset_table.valid is False
    assert len(storage._byte_offset_table) == 0

    storage.close()


def test_csv_storage_swap_defends_against_missing_temp_table(tmpdir):
    """Test _swap_temp_with_primary() defends against a missing/None temp table by invalidating the primary."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    storage.append([["0", "m0", "v=0"]])
    storage.reindex_positions()
    assert storage._byte_offset_table.valid is True

    storage._init_temp_storage()
    storage.append([["0", "m0", "v=0"]], temporary=True)

    # Simulate the defensive scenario directly.
    storage._temp_byte_offset_table = None

    storage._swap_temp_with_primary()

    assert storage._byte_offset_table.valid is False

    storage._cleanup_temp_storage()
    storage.close()


def test_csv_storage_offset_table_end_to_end(tmpdir):
    """End-to-end test: random-access reads, incremental appends, and a full rewrite all stay correct."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)

    rows = _sample_rows(500)
    storage.append(rows)
    storage.reindex_positions()

    # Random-access reads work for arbitrary positions.
    results = list(storage.get_items_by_positions([499, 0, 250]))
    assert results == [(0, rows[0]), (250, rows[250]), (499, rows[499])]

    # Incremental appends are immediately queryable.
    storage.append([["500", "m500", "v=500"]])
    assert list(storage.get_items_by_positions([500])) == [
        (500, ["500", "m500", "v=500"])
    ]

    # A full rewrite (simulating a remove/update) still yields correct,
    # valid offsets afterward.
    surviving = [rows[i] for i in range(0, 500, 10)]
    storage._init_temp_storage()
    for row in surviving:
        storage.append([row], temporary=True)
    storage._swap_temp_with_primary()
    storage._cleanup_temp_storage()

    assert len(storage._byte_offset_table) == len(surviving)
    final_results = list(storage.get_items_by_positions(range(len(surviving))))
    assert [row for _, row in final_results] == surviving

    storage.close()
