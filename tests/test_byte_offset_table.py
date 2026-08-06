"""Tests for the byte-offset table: the low-level row-offset iteration
helper (_iter_rows_with_offsets) and the ByteOffsetTable class itself.

CSVStorage-level integration (how the table is built/updated/consulted
as part of open/append/write) is covered separately in
test_csv_storage_byte_offsets.py.
"""

import csv
import os

from tinyflux.byte_offset_table import _iter_rows_with_offsets, ByteOffsetTable


def test_iter_rows_with_offsets_empty_file(tmpdir):
    """Test an empty file yields no rows."""
    path = os.path.join(tmpdir, "test.csv")
    open(path, "w").close()

    with open(path, "r", newline="") as f:
        assert list(_iter_rows_with_offsets(f)) == []


def test_iter_rows_with_offsets_single_row(tmpdir):
    """Test a single-row file yields offset 0 and the correct row."""
    path = os.path.join(tmpdir, "test.csv")

    with open(path, "w", newline="") as f:
        csv.writer(f).writerow(["a", "b", "c"])

    with open(path, "r", newline="") as f:
        results = list(_iter_rows_with_offsets(f))

    assert results == [(0, ["a", "b", "c"])]


def test_iter_rows_with_offsets_multiple_rows(tmpdir):
    """Test multiple rows yield strictly increasing, unique offsets in order."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i), f"m{i}", f"v={i}"] for i in range(25)]

    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)

    with open(path, "r", newline="") as f:
        results = list(_iter_rows_with_offsets(f))

    assert [row for _, row in results] == rows
    offsets = [offset for offset, _ in results]

    assert offsets == sorted(
        offsets
    )  # offsets must be in strictly increasing order
    assert len(set(offsets)) == len(offsets)  # offsets must be unique
    assert offsets[0] == 0


def test_iter_rows_with_offsets_embedded_newline(tmpdir):
    """Test a quoted field with an embedded newline is handled correctly."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [
        ["2024-01-01T00:00:00", "m1", "a=1", "b=2"],
        ["2024-01-01T00:00:01", "m2", "x=hello\nworld", "y=3"],
        ["2024-01-01T00:00:02", "m3", "a=1", "b=2"],
    ]

    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)

    with open(path, "r", newline="") as f:
        results = list(_iter_rows_with_offsets(f))

    assert [row for _, row in results] == rows


def test_iter_rows_with_offsets_seek_roundtrip(tmpdir):
    """Test every recorded offset can be seeked to and re-read correctly."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [
        ["2024-01-01T00:00:00", "m1", "a=1", "b=2"],
        ["2024-01-01T00:00:01", "m2", "x=hello\nworld", "y=3"],
        ["2024-01-01T00:00:02", "m3", "a=1", "b=2"],
        ["2024-01-01T00:00:03", "m4", 'quoted,"with,comma"', "y=3"],
    ]

    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)

    with open(path, "r", newline="") as f:
        expected = list(_iter_rows_with_offsets(f))

    with open(path, "r", newline="") as f:
        for offset, expected_row in expected:
            f.seek(offset)  # shifting the cursor to the offset position
            got_offset, got_row = next(_iter_rows_with_offsets(f))
            assert got_offset == offset
            assert got_row == expected_row


def test_iter_rows_with_offsets_from_nonzero_start(tmpdir):
    """Test the helper works starting from any handle position, not just 0."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i)] for i in range(5)]

    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)

    with open(path, "r", newline="") as f:
        full = list(_iter_rows_with_offsets(f))

    third_offset = full[2][0]  # getting the offset for the third row

    with open(path, "r", newline="") as f:
        f.seek(third_offset)
        partial = list(_iter_rows_with_offsets(f))

    assert partial == full[2:]


def test_iter_rows_with_offsets_matches_plain_csv_reader(tmpdir):
    """Test row content exactly matches plain csv.reader, offsets aside."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [
        ["a", "b", "c"],
        ["", "", ""],
        ["has,comma", 'has"quote', "has\nnewline"],
        ["unicode_\u00e9\u00e8", "\u4e2d\u6587", "emoji_\U0001f600"],
        ["trailing space ", " leading space"],
        ["123", "45.67", "-8"],
    ]

    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)

    with open(path, "r", newline="") as f:
        plain = list(csv.reader(f))

    with open(path, "r", newline="") as f:
        via_helper = [row for _, row in _iter_rows_with_offsets(f)]

    assert plain == via_helper == rows


def test_iter_rows_with_offsets_csv_kwargs_passthrough(tmpdir):
    """Test that csv dialect kwargs (e.g. delimiter) are honored."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [["a", "b"], ["c", "d"]]

    with open(path, "w", newline="") as f:
        csv.writer(f, delimiter="|").writerows(rows)

    with open(path, "r", newline="") as f:
        results = list(_iter_rows_with_offsets(f, delimiter="|"))

    assert [row for _, row in results] == rows


def test_iter_rows_with_offsets_trailing_newline_only(tmpdir):
    """Test a file with only a trailing newline yields no phantom row."""
    path = os.path.join(tmpdir, "test.csv")

    with open(path, "w", newline="") as f:
        csv.writer(f).writerow(["a", "b"])

    with open(path, "r", newline="") as f:
        results = list(_iter_rows_with_offsets(f))

    assert [row for _, row in results] == [["a", "b"]]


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

    def tell(self):
        return self._real_handle.tell()


def _write_rows(path, rows):
    """Write rows straight to disk with a plain csv.writer."""
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)


def test_byte_offset_table_build_empty_file(tmpdir):
    """Test building from an empty file yields a valid, empty table."""
    path = os.path.join(tmpdir, "test.csv")
    open(path, "w").close()

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    assert table.valid is True
    assert len(table) == 0


def test_byte_offset_table_build_matches_ground_truth(tmpdir):
    """Test build() matches offsets from a direct ground-truth scan."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i), f"m{i}", f"v={i}"] for i in range(50)]
    _write_rows(path, rows)

    with open(path, "r", newline="") as f:
        expected_offsets = [offset for offset, _ in _iter_rows_with_offsets(f)]

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    assert table.valid is True
    assert len(table) == len(rows) == len(expected_offsets)
    for position, expected_offset in enumerate(expected_offsets):
        assert table.get(position) == expected_offset


def test_byte_offset_table_from_nonzero_handle_position(tmpdir):
    """Test build() ignores the handle's incoming position, always reading from the start."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i)] for i in range(10)]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        f.seek(20)  # shifting the cursor to non-zero position
        table.build(f)

    assert len(table) == len(rows)


def test_byte_offset_table_build_can_be_repeated(tmpdir):
    """Test build() can be called again and reflects the file's new content."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"], ["b"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)
    assert len(table) == 2

    _write_rows(path, [["a"], ["b"], ["c"], ["d"]])  # rewriting the file

    with open(path, "r", newline="") as f:
        table.build(f)
    assert len(table) == 4


def test_byte_offset_table_build_failure_invalidates(tmpdir):
    """Test a failed build() leaves the table invalid and empty, not stale.

    This is the core crash-safety guarantee: if scanning is interrupted
    partway through (I/O error, malformed data, etc.), the table must
    never be left in a partially-populated state that a caller could
    mistake for complete and correct.
    """
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i)] for i in range(10)]
    _write_rows(path, rows)

    # First, populate the table successfully.
    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)
    assert table.valid is True
    assert len(table) == 10

    # Now force a failure partway through a rebuild, via a handle whose
    # readline() raises after a few successful calls.
    class _FlakyHandle:
        def __init__(self, real_handle, fail_after):
            self._real_handle = real_handle
            self._calls = 0
            self._fail_after = fail_after

        def seek(self, *args, **kwargs):
            return self._real_handle.seek(*args, **kwargs)

        def tell(self):
            return self._real_handle.tell()

        def readline(self, *args, **kwargs):
            self._calls += 1
            if self._calls > self._fail_after:
                raise OSError("simulated read failure")
            return self._real_handle.readline(*args, **kwargs)

    with open(path, "r", newline="") as f:
        flaky = _FlakyHandle(f, fail_after=3)
        try:
            table.build(flaky)
            assert False, "expected OSError to propagate"
        except OSError:
            pass

    # The table must not keep serving the old (now potentially stale)
    # data, nor any partial data from the failed attempt.
    assert table.valid is False
    assert len(table) == 0


def test_byte_offset_table_append_no_op_when_invalid():
    """Test append() is a no-op on an invalid (never-built) table."""
    table = ByteOffsetTable()
    assert table.valid is False

    table.append(123)

    assert table.valid is False
    assert len(table) == 0


def test_byte_offset_table_append_extends_valid_table(tmpdir):
    """Test append() adds exactly one offset to an already-valid table."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"], ["b"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)
    assert len(table) == 2

    table.append(999)

    assert len(table) == 3
    assert table.get(2) == 999


def test_byte_offset_table_extend_multiple_offsets(tmpdir):
    """Test extend() adds several offsets in the given order."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)
    assert len(table) == 1

    table.extend([10, 20, 30])

    assert len(table) == 4
    assert table.get(1) == 10
    assert table.get(2) == 20
    assert table.get(3) == 30


def test_byte_offset_table_extend_no_op_when_invalid():
    """Test extend() is a no-op on an invalid table, like append()."""
    table = ByteOffsetTable()

    table.extend([1, 2, 3])

    assert table.valid is False
    assert len(table) == 0


def test_byte_offset_table_get_raises_when_invalid():
    """Test get() raises on an invalid table rather than returning nonsense."""
    table = ByteOffsetTable()

    try:
        table.get(0)
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_byte_offset_table_get_out_of_range_raises(tmpdir):
    """Test get() raises IndexError for an out-of-range row position."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"], ["b"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    try:
        table.get(2)
        assert False, "expected IndexError"
    except IndexError:
        pass

    try:
        table.get(-1)
        assert False, "expected IndexError"
    except IndexError:
        pass


def test_byte_offset_table_invalidate_clears_state(tmpdir):
    """Test invalidate() discards offsets and marks the table unusable."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"], ["b"], ["c"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)
    assert table.valid is True
    assert len(table) == 3

    table.invalidate()

    assert table.valid is False
    assert len(table) == 0


def test_byte_offset_table_invalidate_then_rebuild_recovers(tmpdir):
    """Test a table can be rebuilt and reused after invalidate()."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"], ["b"], ["c"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)
    table.invalidate()
    assert table.valid is False

    with open(path, "r", newline="") as f:
        table.build(f)

    assert table.valid is True
    assert len(table) == 3


def test_byte_offset_table_read_rows_at_positions_raises_when_invalid():
    """Test read_rows_at_positions() raises on an invalid table."""
    table = ByteOffsetTable()

    try:
        list(table.read_rows_at_positions(None, [0]))
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_byte_offset_table_read_rows_at_positions_empty_input(tmpdir):
    """Test read_rows_at_positions() with no positions yields nothing."""
    path = os.path.join(tmpdir, "test.csv")
    _write_rows(path, [["a"], ["b"]])

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    with open(path, "r", newline="") as f:
        results = list(table.read_rows_at_positions(f, []))

    assert results == []


def test_byte_offset_table_read_rows_at_positions_subset(tmpdir):
    """Test read_rows_at_positions() returns exactly the requested rows."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i), f"v{i}"] for i in range(20)]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    requested = [15, 3, 7, 3]  # unsorted, with a duplicate.
    with open(path, "r", newline="") as f:
        results = list(table.read_rows_at_positions(f, requested))

    # Duplicates collapse, and results come back ordered by position
    # (equivalently, ascending byte offset) for sequential disk access.
    assert results == [(3, rows[3]), (7, rows[7]), (15, rows[15])]


def test_byte_offset_table_read_rows_at_positions_all_rows(tmpdir):
    """Test requesting every position matches a full ground-truth scan."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i), f"v{i}"] for i in range(30)]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    with open(path, "r", newline="") as f:
        results = list(table.read_rows_at_positions(f, range(30)))

    assert [row for _, row in results] == rows


def test_byte_offset_table_read_rows_at_positions_accepts_generator(tmpdir):
    """Test read_rows_at_positions() accepts a generator, not just a list."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i)] for i in range(10)]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    with open(path, "r", newline="") as f:
        results = list(table.read_rows_at_positions(f, (i for i in [1, 4, 8])))

    assert results == [(1, rows[1]), (4, rows[4]), (8, rows[8])]


def test_byte_offset_table_read_rows_at_positions_embedded_newline(tmpdir):
    """Test random-access reads correctly handle multi-line quoted rows."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [
        ["r0", "a=1"],
        ["r1", "x=hello\nworld"],
        ["r2", "a=1"],
    ]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    with open(path, "r", newline="") as f:
        results = list(table.read_rows_at_positions(f, [1]))

    assert results == [(1, rows[1])]


def test_byte_offset_table_read_rows_at_positions_is_true_random_access(tmpdir):
    """Test fetching a late row performs O(1) seeks, not a full scan.

    This is the whole point of the feature: proves that reading a row
    near the end of a large file does not require reading through all
    the rows before it.
    """
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i)] for i in range(2000)]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    with open(path, "r", newline="") as f:
        counting_handle = _CountingHandle(f)
        results = list(table.read_rows_at_positions(counting_handle, [1999]))

    assert results == [(1999, rows[1999])]
    # Exactly one seek for the single requested row, and only enough
    # readline() calls to parse that one row (not the 2000 preceding
    # ones).
    assert counting_handle.seek_calls == 1
    assert counting_handle.readline_calls <= 2


def test_byte_offset_table_read_rows_at_positions_multiple_are_ascending_seeks(
    tmpdir,
):
    """Test multiple requested positions are visited in ascending order."""
    path = os.path.join(tmpdir, "test.csv")
    rows = [[str(i)] for i in range(100)]
    _write_rows(path, rows)

    table = ByteOffsetTable()
    with open(path, "r", newline="") as f:
        table.build(f)

    seen_seek_targets = []
    with open(path, "r", newline="") as f:
        real_seek = f.seek

        def _tracking_seek(offset, *args, **kwargs):
            seen_seek_targets.append(offset)
            return real_seek(offset, *args, **kwargs)

        f.seek = _tracking_seek  # type: ignore[method-assign]
        list(table.read_rows_at_positions(f, [80, 5, 50]))

    assert seen_seek_targets == sorted(seen_seek_targets)
