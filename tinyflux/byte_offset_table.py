"""In-memory byte-offset table for CSVStorage's random-access reads.

A CSV file only supports sequential reads: finding the Nth row normally
means reading and discarding every row before it. The ByteOffsetTable
records the starting byte offset of every row as it's built, so a later
lookup by row position can `seek()` straight to the row it wants instead
of scanning from the top of the file.

The table is owned and driven entirely by CSVStorage: it's (re)built on
open and on any full rewrite, extended incrementally on append, and
invalidated whenever CSVStorage can no longer guarantee it's accurate
(e.g. a write failed partway through).
"""

import csv
from typing import Any, Iterator, Sequence, Tuple, List, Iterable

CSVRow = Sequence[str]


def _iter_rows_with_offsets(
    handle: Any, fast_offsets: bool = False, **csv_kwargs: Any
) -> Iterator[Tuple[int, CSVRow]]:
    """Iterate a CSV file, yielding each row with its starting byte offset.

    Rows are fed to `csv.reader` one physical line at a time (via
    `readline()`, rather than handing the reader the file object
    directly) so that a byte offset can be captured for each logical
    row before the reader consumes it -- including rows whose fields
    contain embedded newlines, which span more than one physical line.

    Args:
        handle: An open, readable file handle positioned wherever the
            caller wants iteration to start.
        fast_offsets: If True, track the byte offset locally from the
            length of each line read, instead of calling `handle.tell()`
            once per row (which is expensive on a text-mode
            `TextIOWrapper`, since it has to reconcile encoder/buffer
            state to return an exact position). This is only correct
            when the handle's newline mode performs no translation on
            read (newline in ("", "\\n")) -- callers are responsible
            for that guarantee, since it can't be inferred from the
            handle itself.
        **csv_kwargs: Passed through to `csv.reader`.

    Yields:
        (offset, row) tuples, in file order, where offset is the byte
        position at which that row starts.
    """
    encoding = handle.encoding if fast_offsets else None
    pos = handle.tell() if fast_offsets else 0

    def _line_source() -> Iterator[str]:
        nonlocal pos
        while True:
            # readline() rather than iterating the handle directly, to
            # avoid the read-ahead buffering a for-loop over the handle
            # would otherwise do -- which would advance the handle's
            # position past the row we're about to report the offset
            # for.
            line = handle.readline()

            if not line:
                return

            if fast_offsets:
                pos += len(line.encode(encoding))

            yield line

    reader = csv.reader(_line_source(), **csv_kwargs)

    while True:
        offset = pos if fast_offsets else handle.tell()

        try:
            row = next(reader)
        except StopIteration:
            return

        yield offset, row


class ByteOffsetTable:
    """An in-memory mapping of storage row numbers to CSV byte offsets.

    Owns the complete lifecycle of the offset table: building it from a
    file, extending it as rows are appended, and invalidating it when
    it can no longer be trusted. A table is only ever consulted while
    `valid` is True; storage code is expected to fall back to a full
    scan otherwise.
    """

    def __init__(self) -> None:
        """Init a ByteOffsetTable instance, empty and invalid."""
        self._offsets: List[int] = []
        self._valid: bool = False

    @property
    def valid(self) -> bool:
        """Whether the table's offsets can currently be trusted."""
        return self._valid

    def __len__(self) -> int:
        """Return the number of rows currently tracked."""
        return len(self._offsets)

    def build(
        self, handle: Any, fast_offsets: bool = False, **csv_kwargs: Any
    ) -> None:
        """(Re)build the table from scratch by scanning `handle`.

        Args:
            handle: An open, readable file handle. Reading starts from
                the beginning of the file regardless of the handle's
                current position.
            fast_offsets: See `_iter_rows_with_offsets`.
            **csv_kwargs: Passed through to the underlying CSV reader.

        Raises:
            Whatever the underlying read/parse raises. On any such
            failure, the table is invalidated before the exception is
            re-raised, since a partially built table cannot be trusted.
        """
        handle.seek(0)
        new_offsets = []

        try:
            for offset, _row in _iter_rows_with_offsets(
                handle, fast_offsets=fast_offsets, **csv_kwargs
            ):
                new_offsets.append(offset)
        except Exception:
            self.invalidate()
            raise

        self._offsets = new_offsets
        self._valid = True

    def build_with_passthrough(
        self, handle: Any, fast_offsets: bool = False, **csv_kwargs: Any
    ) -> Iterator[CSVRow]:
        """Like `build`, but yields each row as it's read.

        Lets a caller that is already driving a full pass over the file
        for another purpose (e.g. building the in-memory index) rebuild
        this table from that same pass, instead of `build()` making a
        second, separate pass over the file.

        The table is only updated once the generator has been fully
        consumed -- an abandoned partial iteration leaves the table
        unchanged, since there's no way to know at that point whether
        the offsets collected so far cover every row.

        Args:
            handle: An open, readable file handle. Reading starts from
                the beginning of the file regardless of the handle's
                current position.
            fast_offsets: See `_iter_rows_with_offsets`.
            **csv_kwargs: Passed through to the underlying CSV reader.

        Yields:
            Each row, in file order.

        Raises:
            Whatever the underlying read/parse raises. On any such
            failure, the table is invalidated before the exception is
            re-raised.
        """
        handle.seek(0)
        new_offsets = []

        try:
            for offset, row in _iter_rows_with_offsets(
                handle, fast_offsets=fast_offsets, **csv_kwargs
            ):
                new_offsets.append(offset)
                yield row
        except Exception:
            self.invalidate()
            raise

        self._offsets = new_offsets
        self._valid = True

    def append(self, offset: int) -> None:
        """Record the offset of a single row appended to the end of the file.

        A no-op while the table is invalid, since there's nothing
        correct to append to.

        Args:
            offset: The byte offset the new row starts at.
        """
        if not self._valid:
            return

        self._offsets.append(offset)

    def extend(self, offsets: Iterable[int]) -> None:
        """Record the offsets of several rows appended to the end of the file.

        A no-op while the table is invalid, since there's nothing
        correct to extend.

        Args:
            offsets: The byte offsets of the new rows, in file order.
        """
        if not self._valid:
            return

        self._offsets.extend(offsets)

    def get(self, position: int) -> int:
        """Return the byte offset of the row at the given position.

        Args:
            position: A 0-indexed row position.

        Returns:
            The byte offset that row starts at.

        Raises:
            RuntimeError: If the table is not valid.
            IndexError: If position is out of range for this table.
        """
        if not self._valid:
            raise RuntimeError(
                "ByteOffsetTable is not valid; call build() first"
            )

        if position < 0 or position >= len(self._offsets):
            raise IndexError(
                f"Row position {position} is out of range for a table "
                f"of {len(self._offsets)} rows."
            )

        return self._offsets[position]

    def invalidate(self) -> None:
        """Discard all offsets and mark the table as not trustworthy."""
        self._offsets = []
        self._valid = False

    def read_rows_at_positions(
        self, handle: Any, positions: Iterable[int], **csv_kwargs: Any
    ) -> Iterator[Tuple[int, CSVRow]]:
        """Read only the rows at the given positions, via random access.

        Positions are visited in ascending order (independent of the
        order given), so reads move forward through the file rather
        than seeking backward and forward.

        Args:
            handle: An open, readable file handle.
            positions: 0-indexed row positions to read.
            **csv_kwargs: Passed through to the underlying CSV reader.

        Yields:
            (position, row) tuples. Not necessarily in the order given
            in positions, since positions are visited in ascending
            order.

        Raises:
            RuntimeError: If the table is not valid.
            IndexError: If any position is out of range for this table.
        """
        if not self._valid:
            raise RuntimeError(
                "ByteOffsetTable is not valid; call build() first."
            )

        for position in sorted(set(positions)):
            offset = self.get(position)
            handle.seek(offset)

            # Only the first row is wanted -- _iter_rows_with_offsets
            # is used here (rather than a plain csv.reader) so that a
            # logical row spanning multiple physical lines (an embedded
            # newline in a quoted field) is parsed correctly.
            _, row = next(_iter_rows_with_offsets(handle, **csv_kwargs))

            yield position, row
