"""Definition of TinyFlux storages classes.

Storage defines an abstract base case using the built-in ABC of python. This
class defines the requires abstract methods of read, write, and append, as well
as getters and setters for attributes required to reindex the data.

A storage object will manage data with a file handle, or in memory.

A storage class is provided to the TinyFlux facade as an initial argument.  The
TinyFlux instance will manage the lifecycle of the storage instance.

Usage:
    >>> my_mem_db = TinyFlux(storage=MemoryStorage)
    >>> my_csv_db = TinyFlux('path/to/my.csv', storage=CSVStorage)
"""

from abc import ABC, abstractmethod
import csv
from datetime import datetime
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

from typing import (
    Any,
    Iterable,
    Iterator,
    List,
    Optional,
    Sequence,
    Tuple,
    Union,
)
import _csv

from .byte_offset_table import ByteOffsetTable
from .point import Point

MemStorageItem = Point
CSVStorageItem = Sequence[str]


def create_file(path: Union[str, Path], create_dirs: bool) -> None:
    """Create a file if it doesn't exist yet.

    Args:
        path: The file to create.
        create_dirs: Whether to create all missing parent directories.
    """
    if create_dirs:
        base_dir = os.path.dirname(path)

        # Check if we need to create missing parent directories
        if not os.path.exists(base_dir):
            os.makedirs(base_dir)

    # Create the file by opening it in 'a' mode which creates the file if it
    # does not exist yet but does not modify its contents
    with open(path, "a"):
        pass

    return


class Storage(ABC):  # pragma: no cover
    """The abstract base class for all storage types for TinyFlux.

    Defines an extensible, static interface with required read/write ops and
    index-related getter/setters.

    Custom storage classes should inherit like so:
        >>> from tinyflux import Storage
        >>> class MyStorageClass(Storage):
                ...
    """

    _initially_empty: bool

    @property
    def can_append(self) -> bool:
        """Can append to DB."""
        return True

    @property
    def can_read(self) -> bool:
        """Can read the DB."""
        return True

    @property
    def can_write(self) -> bool:
        """Can write to DB."""
        return True

    @abstractmethod
    def __iter__(self) -> Iterator[Union[MemStorageItem, CSVStorageItem]]:
        """Return a generator for items in storage."""
        ...

    @abstractmethod
    def __len__(self) -> int:
        """Return the number of items."""
        ...

    @abstractmethod
    def append(self, points: List[Any], temporary: bool = False) -> None:
        """Append points to the store.

        Args:
            points: A list of Point objects.
            temporary: Whether or not to append to temporary storage.
        """
        ...

    def close(self) -> None:
        """Perform clean up ops."""
        ...

    def get_items_by_positions(
        self, positions: Iterable[int]
    ) -> Iterator[Tuple[int, Union[MemStorageItem, CSVStorageItem]]]:
        """Return only the items at the given positions.

        Default implementation: a single scan of the store, yielding
        items as their position is reached. Storage subclasses capable
        of true random access (e.g. CSVStorage, via its byte-offset
        table) should override this to avoid scanning past every item.

        Args:
            positions: 0-indexed item positions to return.

        Yields:
            (position, item) tuples, in storage order.
        """
        wanted = set(positions)

        for i, item in enumerate(self):
            if i in wanted:
                yield i, item

    @abstractmethod
    def read(self) -> List[Point]:
        """Read from the store.

        Re-ordering the data after a read provides TinyFlux with the ability to
        build an index.

        Args:
            reindex_on_read: Reorder the store after data is read.

        Returns:
            A list of Points.
        """
        return list(self._deserialize_storage_item(i) for i in iter(self))

    def iter_for_reindex(self) -> Iterator[Any]:
        """Iterate items for building the index.

        Storage subclasses that maintain auxiliary positional
        bookkeeping (e.g. a byte-offset table) may override this to
        populate it from this same pass, instead of a separate one.
        """
        return iter(self)

    def reindex_positions(self) -> None:
        """Rebuild whatever positional bookkeeping this storage keeps.

        Default implementation is a no-op, for storage types with no
        such bookkeeping (e.g. MemoryStorage).
        """
        return

    @abstractmethod
    def reset(self) -> None:
        """Reset the storage instance.

        Removes all data.
        """
        ...

    @abstractmethod
    def _deserialize_measurement(self, item: Any) -> str:
        """Deserialize an item from storage to a measurement."""
        ...

    @abstractmethod
    def _deserialize_timestamp(self, item: Any) -> datetime:
        """Deserialize an item from storage to a timestamp."""
        ...

    @abstractmethod
    def _deserialize_storage_item(self, item: Any) -> Point:
        """Deserialize an item from storage to a Point."""
        ...

    @abstractmethod
    def _serialize_point(self, point: Point, *args: Any, **kwargs: Any) -> Any:
        """Serialize a point to an item for storage."""
        ...

    @abstractmethod
    def _swap_temp_with_primary(self) -> None:
        """Swap primary data store with temporary data store."""
        ...

    @abstractmethod
    def _write(self, items: List[Any]) -> None:
        """Write to the store.

        This function should overwrite the entire file.

        Args:
            points: A list of Point objects.
            temporary: Whether or not to write to temporary storage.
        """
        ...


class _OffsetTrackingWriter:
    """File-like wrapper that tracks the current byte offset locally.

    `TextIOWrapper.tell()` is expensive -- it has to reconcile encoder
    and buffer state to return an exact byte position -- so calling it
    once per row while appending a large batch is a measurable cost.
    This wrapper is handed to csv.writer in place of the real handle so
    each row's starting offset can be read via `tell()` cheaply, while
    the real handle only ever has its own `tell()` called once per
    batch (to establish the starting position).

    Only valid when the handle's newline mode performs no '\\n'
    translation on write (i.e. newline in ("", "\\n")), since otherwise
    the bytes actually written could differ from `s.encode(...)`.
    """

    __slots__ = ("_handle", "_encoding", "_pos")

    def __init__(self, handle: Any, start_pos: int) -> None:
        """Init the wrapper.

        Args:
            handle: The real, open text-mode file handle to mirror
                writes to.
            start_pos: The handle's current byte position (i.e. one
                real `handle.tell()` call), used as the starting point
                for locally-tracked positions.
        """
        self._handle = handle
        self._encoding = handle.encoding
        self._pos = start_pos

    def write(self, s: str) -> None:
        """Write `s` to the real handle and advance the tracked position."""
        self._handle.write(s)
        self._pos += len(s.encode(self._encoding))

    def tell(self) -> int:
        """Return the locally-tracked byte position (no real I/O)."""
        return self._pos


class CSVStorage(Storage):
    """Define the default storage instance for TinyFlux, a CSV store.

    CSV provides append-only writes, which is efficient for high-frequency
    writes, common to time-series datasets.

    Usage:
        >>> from tinyflux import CSVStorage
        >>> db = TinyFlux("my_csv_store.csv", storage=CSVStorage)
    """

    _timestamp_idx = 0
    _measurement_idx = 1

    def __init__(
        self,
        path: Union[str, Path],
        create_dirs: bool = False,
        encoding: Optional[str] = None,
        access_mode: str = "r+",
        flush_on_insert: bool = True,
        newline: Optional[str] = "",
        **kwargs: Any,
    ) -> None:
        """Init a CSVStorage instance.

        This will init a file object to the specified filepath. No reads are
        performed by default, so we don't know if data is present and
        therefore, the _initially_empty attribute is set to False.

        Args:
            path: Path to file.
            create_dirs: Create parent subdirectories.
            encoding: File encoding.
            access_mode: File access mode.
            flush_on_insert: Whether or not to flush IO buffer immediately.
            newline: Determines how to parse newline characters from the stream
        """
        super().__init__()
        self._encoding = encoding
        self._mode = access_mode
        self.kwargs = kwargs
        self._latest_time = None
        self._initially_empty = False
        self._path = path
        self._flush_on_insert = flush_on_insert
        self._newline = newline

        # Create the file if it doesn't exist and creating is allowed.
        if any(i in self._mode for i in ("+", "w", "a")):
            create_file(path, create_dirs=create_dirs)

        # Open the file for reading/writing
        self._handle = open(
            path, mode=self._mode, encoding=encoding, newline=self._newline
        )

        # Open a tempfile.
        self._temp_handle: Optional[Any] = None

        # Check if there is already data in the file.
        self._check_for_existing_data()

        # For an empty file, build the (trivially empty) table eagerly
        # so it's valid from the start -- TinyFlux skips reindex() for
        # an initially-empty storage (see database.py __init__), which
        # is otherwise what populates this table for existing data.
        self._byte_offset_table = ByteOffsetTable()
        if self._initially_empty and self._mode in ("r+", "r", "w+", "a+"):
            self._byte_offset_table.build(
                self._handle,
                fast_offsets=self._fast_offsets_safe,
                **self.kwargs,
            )
        self._temp_byte_offset_table: Optional[ByteOffsetTable] = None

    @property
    def _fast_offsets_safe(self) -> bool:
        """Whether byte offsets can be tracked locally on read/write.

        Only true when the handle's newline mode performs no '\\n'
        translation (newline in ("", "\\n")), since fast offset
        tracking relies on the string length written/read matching
        the actual bytes on disk exactly.
        """
        return self._newline in ("", "\n")

    @property
    def can_append(self) -> bool:
        """Return whether or not appends can occur."""
        if self._mode not in ("r+", "w", "w+", "a", "a+"):
            raise IOError(
                f'Cannot update the database. Access mode is "{self._mode}"'
            )

        return True

    @property
    def can_read(self) -> bool:
        """Return whether or not reads can occur."""
        if self._mode not in ("r+", "r", "w+", "a+"):
            raise IOError(
                f'Cannot update the database. Access mode is "{self._mode}"'
            )

        return True

    @property
    def can_write(self) -> bool:
        """Return whether or not writes can occur."""
        if self._mode not in ("r+", "w", "w+"):
            raise IOError(
                f'Cannot update the database. Access mode is "{self._mode}"'
            )

        return True

    def __iter__(self) -> _csv.reader:  # type: ignore
        """Return a CSV reader object that can be iterated over."""
        self._handle.seek(0)

        return csv.reader(self._handle, **self.kwargs)

    def __len__(self) -> int:
        """Return the number of items."""
        self._handle.seek(0)

        return sum(1 for _ in self._handle)

    def append(
        self, items: List[CSVStorageItem], temporary: bool = False
    ) -> None:
        """Append points to the CSV store.

        Also extends the relevant byte-offset table with each new row's
        starting offset, so it stays in sync with the file without
        needing a rebuild. If the write fails partway through, that
        table is invalidated instead, since it can no longer be
        trusted to match what's actually on disk.

        Args:
            items: A list of objects.
            temporary: Whether or not to append to temporary storage.
        """
        # Switch on temporary arg.
        if temporary:
            if not self._temp_handle:
                raise IOError
            else:
                handle = self._temp_handle
                offset_table = self._temp_byte_offset_table
        else:
            handle = self._handle
            offset_table = self._byte_offset_table

        new_offsets = []
        try:
            handle.seek(0, os.SEEK_END)

            # Track each row's starting offset locally rather than
            # calling handle.tell() per row, unless the newline mode
            # means the tracked byte count could drift from what's
            # actually written (see _OffsetTrackingWriter).
            if self._fast_offsets_safe:
                target = _OffsetTrackingWriter(handle, handle.tell())
            else:
                target = handle

            csv_writer = csv.writer(target, **self.kwargs)

            # Iterate over the points.
            for item in items:
                new_offsets.append(target.tell())
                # Write the row.
                csv_writer.writerow(item)

            if self._flush_on_insert:
                # Ensure the file has been written.
                handle.flush()
                os.fsync(handle.fileno())

                # Remove data that is behind the new cursor.
                handle.truncate()
        except Exception:
            if offset_table is not None:
                offset_table.invalidate()
            raise

        if offset_table is not None:
            offset_table.extend(new_offsets)

        return

    def close(self) -> None:
        """Clean up data store.

        Closes the file object.
        """
        self._handle.close()

        return

    def get_items_by_positions(
        self, positions: Iterable[int]
    ) -> Iterator[Tuple[int, CSVStorageItem]]:
        """Return only the rows at the given positions.

        Uses the byte-offset table for true random-access reads when
        it's valid; otherwise falls back to a single full scan (the
        base class implementation).

        Args:
            positions: 0-indexed row positions to return.

        Yields:
            (position, row) tuples.
        """
        if self._byte_offset_table.valid:
            yield from self._byte_offset_table.read_rows_at_positions(
                self._handle, positions, **self.kwargs
            )
            return

        yield from super().get_items_by_positions(positions)

    def iter_for_reindex(self) -> Iterator[CSVStorageItem]:
        """Iterate rows for index building.

        Populates the byte-offset table from this same pass over the
        file, instead of the separate full pass reindex_positions()
        would otherwise require.
        """
        yield from self._byte_offset_table.build_with_passthrough(
            self._handle,
            fast_offsets=self._fast_offsets_safe,
            **self.kwargs,
        )

    def read(self) -> List[Point]:
        """Read all items from the storage into memory.

        Returns:
            A list of Point objects.
        """
        return super().read()

    def reindex_positions(self) -> None:
        """Rebuild the byte-offset table with a dedicated full scan.

        Prefer `iter_for_reindex()` when also building the in-memory
        index, so the two don't each make their own full pass over the
        file. This method exists for rebuilding the offset table on its
        own, independent of the index.
        """
        self._byte_offset_table.build(
            self._handle,
            fast_offsets=self._fast_offsets_safe,
            **self.kwargs,
        )

    def reset(self) -> None:
        """Reset the storage instance.

        Removes all data.
        """
        self._write([])

        return

    def _check_for_existing_data(self) -> None:
        """Check the file for existing data, w/o reading data into memory."""
        self._handle.seek(0, os.SEEK_END)
        size = self._handle.tell()

        # If the file is empty, flip index_intact to True.
        if not size:
            self._initially_empty = True

        return

    def _cleanup_temp_storage(self) -> None:
        """Clean up temporary storage."""
        if self._temp_handle is not None:
            self._temp_handle.close()
            self._temp_handle = None

        self._temp_byte_offset_table = None

        return

    def _deserialize_measurement(self, row: CSVStorageItem) -> str:
        """Deserialize measurement from a row."""
        return row[self._measurement_idx]

    def _deserialize_storage_item(self, row: CSVStorageItem) -> Point:
        """Deserialize a row from storage to a Point."""
        return Point()._deserialize_from_list(row)

    def _deserialize_timestamp(self, row: CSVStorageItem) -> datetime:
        """Deserialize timestamp from a row."""
        return datetime.fromisoformat(row[self._timestamp_idx])

    def _init_temp_storage(self) -> None:
        """Initialize temporary storage."""
        self._temp_handle = NamedTemporaryFile("w+t", newline="", delete=False)

        # The temp file is always freshly created (newline="" always,
        # regardless of self._newline), so fast_offsets is always safe
        # here. build() on this empty file just marks the table valid,
        # ready for append() to extend as rows are written to it.
        self._temp_byte_offset_table = ByteOffsetTable()
        self._temp_byte_offset_table.build(
            self._temp_handle, fast_offsets=True, **self.kwargs
        )

        return

    def _serialize_point(
        self, point: Point, *args: Any, **kwargs: Any
    ) -> Sequence[Union[str, float, int]]:
        """Serialize a point to an item for storage."""
        return point._serialize_to_list(
            compact_key_prefixes=kwargs.pop("compact_key_prefixes", False)
        )

    def _swap_temp_with_primary(self) -> None:
        """Swap primary data store with temporary data store.

        The primary's byte-offset table is replaced with the temp
        store's own table (built up as rows were written to it via
        append()) rather than rebuilt from the swapped-in file, since
        it already describes exactly that data. If anything about the
        swap fails, or the temp table was never valid, the primary
        table is invalidated instead of left describing stale data.
        """
        if self._temp_handle is not None:
            # Close the primary storage file object.
            self._handle.close()

            try:
                # Copy auxiliary storage to primary location.
                shutil.copy(self._temp_handle.name, self._path)

                # Init a new file object with the initial handle reference.
                self._handle = open(
                    self._path,
                    mode=self._mode,
                    encoding=self._encoding,
                    newline=self._newline,
                )
            except Exception:
                self._byte_offset_table.invalidate()
                raise

            if (
                self._temp_byte_offset_table is not None
                and self._temp_byte_offset_table.valid
            ):
                self._byte_offset_table = self._temp_byte_offset_table
            else:
                self._byte_offset_table.invalidate()

        return

    def _write(self, items: List[CSVStorageItem]) -> None:
        """Write Points to the CSV file.

        Write overwrites all content in the CSV. For appending, see the
        'append' method.

        Rebuilds the byte-offset table from the newly written content
        (or invalidates it, if the mode doesn't support reading it
        back). If the write itself fails partway through, the table is
        invalidated instead, since it can no longer be trusted to match
        what's actually on disk.

        Args:
            items: A list of items to write.
        """
        handle = self._handle
        try:
            # Dump the existing contents.
            handle.seek(0)
            handle.truncate()

            if items:
                # Write the serialized data to the file
                w = csv.writer(handle, **self.kwargs)
                w.writerows(items)

                # Ensure the file has been written.
                handle.flush()
                os.fsync(handle.fileno())

                # Remove data that is behind the new cursor in case the file has
                # gotten shorter
                handle.truncate()

            if self._mode in ("r+", "r", "w+", "a+"):
                self._byte_offset_table.build(
                    handle,
                    fast_offsets=self._fast_offsets_safe,
                    **self.kwargs,
                )
            else:
                self._byte_offset_table.invalidate()
        except Exception:
            self._byte_offset_table.invalidate()
            raise

        return


class MemoryStorage(Storage):
    """Define the in-memory storage instance for TinyFlux.

    Memory is cleaned up along with the parent process.

    Attributes:
        _initially_empty: No data in the storage instance.
        _memory: List of Points.
        _temp_memory: List of Points.

    Usage:
        >>> from tinyflux import MemoryStorage
        >>> db = TinyFlux(storage=MemoryStorage)
    """

    _initially_empty: bool
    _memory: List[MemStorageItem]
    _temp_memory: List[MemStorageItem]

    def __init__(self) -> None:
        """Init a MemoryStorage instance."""
        super().__init__()
        self._initially_empty = True
        self._memory = []
        self._temp_memory: List[MemStorageItem] = []

    def __iter__(self) -> Iterator[Point]:
        """Return a generator to memory that can be iterated over."""
        for point in self._memory:
            yield point

    def __len__(self) -> int:
        """Return the number of items."""
        return len(self._memory)

    def append(
        self, items: List[MemStorageItem], temporary: bool = False
    ) -> None:
        """Append points to the memory.

        Args:
            points: A list of Point objects.
            temporary: Whether or not to append to temporary storage.
        """
        for item in items:
            if temporary:
                self._temp_memory.append(item)
            else:
                self._memory.append(item)

        return

    def read(self) -> List[Point]:
        """Read data from the store.

        Returns:
            A list of Point objects.
        """
        return super().read()

    def reset(self) -> None:
        """Reset the storage instance.

        Removes all data.
        """
        self._write([])

        return

    def _cleanup_temp_storage(self) -> None:
        """Clean up temporary storage."""
        del self._temp_memory
        self._temp_memory = []

        return

    def _deserialize_measurement(self, item: MemStorageItem) -> str:
        """Deserialize measurement from a point."""
        return item.measurement

    def _deserialize_storage_item(self, item: MemStorageItem) -> Point:
        """Deserialize a row from memory to a Point."""
        return item

    def _deserialize_timestamp(self, item: MemStorageItem) -> datetime:
        """Deserialize timestamp from a point."""
        if not item.time:  # pragma: no cover
            raise ValueError

        return item.time

    def _init_temp_storage(self) -> None:
        """Initialize temporary storage."""
        self._temp_memory = []

    def _serialize_point(
        self, point: Point, *args: Any, **kwargs: Any
    ) -> MemStorageItem:
        """Serialize a point to an item for storage."""
        return point

    def _swap_temp_with_primary(self) -> None:
        """Swap primary data store with temporary data store."""
        self._memory = self._temp_memory

        return

    def _write(self, items: List[MemStorageItem]) -> None:
        """Write Points to memory.

        Checks each point to see if the index is intact.

        Write overwrites all content in memory. For appending, see the
        'append' method.

        Args:
            items: A list of Point objects to serialize and write.
            temporary: Whether or not to write to temporary storage.
        """
        del self._memory
        self._memory = items

        return
