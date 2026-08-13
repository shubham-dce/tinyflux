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
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
import struct

from typing import Any, Iterator, List, Optional, Sequence, Union, Dict
import _csv

from .point import Point

MemStorageItem = Point
CSVStorageItem = Sequence[str]
BinaryStorageItem = bytes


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
    def __iter__(
        self,
    ) -> Iterator[Union[MemStorageItem, CSVStorageItem, BinaryStorageItem]]:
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
        else:
            handle = self._handle

        handle.seek(0, os.SEEK_END)

        csv_writer = csv.writer(handle, **self.kwargs)

        # Iterate over the points.
        for item in items:
            # Write the row.
            csv_writer.writerow(item)

        if self._flush_on_insert:
            # Ensure the file has been written.
            handle.flush()
            os.fsync(handle.fileno())

            # Remove data that is behind the new cursor.
            handle.truncate()

        return

    def close(self) -> None:
        """Clean up data store.

        Closes the file object.
        """
        self._handle.close()

        return

    def read(self) -> List[Point]:
        """Read all items from the storage into memory.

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

        return

    def _serialize_point(
        self, point: Point, *args: Any, **kwargs: Any
    ) -> Sequence[Union[str, float, int]]:
        """Serialize a point to an item for storage."""
        return point._serialize_to_list(
            compact_key_prefixes=kwargs.pop("compact_key_prefixes", False)
        )

    def _swap_temp_with_primary(self) -> None:
        """Swap primary data store with temporary data store."""
        if self._temp_handle is not None:
            # Close the primary storage file object.
            self._handle.close()

            # Copy auxiliary storage to primary location.
            shutil.copy(self._temp_handle.name, self._path)

            # Init a new file object with the initial handle reference.
            self._handle = open(
                self._path,
                mode=self._mode,
                encoding=self._encoding,
                newline=self._newline,
            )

        return

    def _write(self, items: List[CSVStorageItem]) -> None:
        """Write Points to the CSV file.

        Checks each point to see if the index is intact.

        Write overwrites all content in the CSV. For appending, see the
        'append' method.

        Args:
            items: A list of items to write.
            temporary: Whether or not to write to temporary storage.
        """
        handle = self._handle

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


class BinaryStorage(Storage):
    """Binary storage backend for TinyFlux.

    Stores each point as a compact binary record on disk.

    Usage:
        >>> from tinyflux import BinaryStorage
        >>> db = TinyFlux("data.tfb", storage=BinaryStorage)
    """

    _MAGIC = b"TFLXBIN1"

    # B = 1 byte, flags
    # H = 2 bytes, string lengths and tag/field counts
    # I = 4 bytes, record length prefix
    # q = 8 bytes signed, timestamps (microseconds since epoch)
    # d = 8 bytes, floating-point field values
    _U8 = struct.Struct("<B")
    _U16 = struct.Struct("<H")
    _U32 = struct.Struct("<I")
    _I64 = struct.Struct("<q")
    _F64 = struct.Struct("<d")

    _EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

    def __init__(
        self,
        path: Union[str, Path],
        create_dirs: bool = False,
        access_mode: str = "r+",
        flush_on_insert: bool = True,
        **kwargs: Any,
    ) -> None:
        """Init a BinaryStorage instance.

        Args:
            path: Path to file.
            create_dirs: Create parent subdirectories.
            access_mode: File access mode.
            flush_on_insert: Whether or not to flush IO buffer immediately.
        """
        super().__init__()
        self._mode = access_mode
        self._path = path
        self._flush_on_insert = flush_on_insert
        self._initially_empty = False
        self._temp_handle: Optional[Any] = None
        self._temp_path: Optional[str] = None

        if any(i in self._mode for i in ("+", "w", "a")):
            create_file(path, create_dirs=create_dirs)

        self._handle = open(path, mode=self._mode + "b")

        self._check_for_existing_data()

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

    def __iter__(self) -> Iterator[BinaryStorageItem]:
        """Return a generator over the raw record bodies in the file."""
        handle = self._handle
        handle.seek(len(self._MAGIC))

        while True:
            length_bytes = handle.read(self._U32.size)

            if len(length_bytes) < self._U32.size:
                break

            (length,) = self._U32.unpack(length_bytes)
            body = handle.read(length)

            if len(body) < length:
                break

            yield body

    def __len__(self) -> int:
        """Return the number of items."""
        return sum(1 for _ in self)

    def append(
        self, items: List[BinaryStorageItem], temporary: bool = False
    ) -> None:
        """Append records to the binary store.

        Args:
            items: A list of encoded records.
            temporary: Whether or not to append to temporary storage.
        """
        if temporary:
            if not self._temp_handle:
                raise IOError
            handle = self._temp_handle
        else:
            handle = self._handle

        handle.seek(0, os.SEEK_END)

        for item in items:
            handle.write(self._U32.pack(len(item)))
            handle.write(item)

        if self._flush_on_insert:
            handle.flush()
            os.fsync(handle.fileno())

        return

    def close(self) -> None:
        """Close the file handle."""
        self._handle.close()

        return

    def read(self) -> List[Point]:
        """Read all items from the storage into memory.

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

    def _check_for_existing_data(self) -> None:
        """Check the file for existing data.

        Writes the header if the file is new.
        """
        self._handle.seek(0, os.SEEK_END)
        size = self._handle.tell()

        if not size:
            self._initially_empty = True

            if self._mode in ("r+", "w", "w+", "a", "a+"):
                self._handle.seek(0)
                self._handle.write(self._MAGIC)
                self._handle.flush()
                os.fsync(self._handle.fileno())

            return

        if self._mode in ("r", "r+", "w+", "a+"):
            self._handle.seek(0)
            if self._handle.read(len(self._MAGIC)) != self._MAGIC:
                raise ValueError(
                    f'File "{self._path}" is not a valid TinyFlux binary file.'
                )

        if size == len(self._MAGIC):
            self._initially_empty = True

        return

    def _cleanup_temp_storage(self) -> None:
        """Clean up temporary storage."""
        if self._temp_handle is not None:
            self._temp_handle.close()
            self._temp_handle = None

        if self._temp_path is not None:
            if os.path.exists(self._temp_path):
                os.remove(self._temp_path)
            self._temp_path = None

        return

    def _deserialize_measurement(self, item: BinaryStorageItem) -> str:
        """Deserialize measurement from a record."""
        (flag,) = self._U8.unpack_from(item, 0)
        offset = self._U8.size + (self._I64.size if flag else 0)
        measurement, _ = self._read_str(item, offset)

        return measurement

    def _deserialize_storage_item(self, item: BinaryStorageItem) -> Point:
        """Deserialize a record from storage to a Point."""
        return self._decode_point(item)

    def _deserialize_timestamp(self, item: BinaryStorageItem) -> datetime:
        """Deserialize timestamp from a record."""
        (flag,) = self._U8.unpack_from(item, 0)

        if not flag:  # pragma: no cover
            raise ValueError

        (micros,) = self._I64.unpack_from(item, 1)

        return self._EPOCH + timedelta(microseconds=micros)

    def _init_temp_storage(self) -> None:
        """Initialize temporary storage."""
        directory = os.path.dirname(os.path.abspath(self._path))
        self._temp_handle = NamedTemporaryFile(
            "wb+", dir=directory, delete=False
        )
        self._temp_path = self._temp_handle.name
        self._temp_handle.write(self._MAGIC)

        return

    def _serialize_point(
        self, point: Point, *args: Any, **kwargs: Any
    ) -> BinaryStorageItem:
        """Serialize a point to a record for storage."""
        kwargs.pop("compact_key_prefixes", None)

        return self._encode_point(point)

    def _swap_temp_with_primary(self) -> None:
        """Swap primary data store with temporary data store."""
        if self._temp_handle is None or self._temp_path is None:
            return

        temp_path = self._temp_path

        self._temp_handle.flush()
        os.fsync(self._temp_handle.fileno())
        self._temp_handle.close()
        self._temp_handle = None

        self._handle.close()
        os.replace(temp_path, self._path)
        self._temp_path = None

        self._handle = open(self._path, mode=self._mode + "b")

        return

    def _write(self, items: List[BinaryStorageItem]) -> None:
        """Write records to the binary file, overwriting all content.

        Write records to the binary file atomically.

        Args:
            items: A list of encoded records to write.
        """
        directory = os.path.dirname(os.path.abspath(self._path))
        tmp = NamedTemporaryFile("wb+", dir=directory, delete=False)

        try:
            tmp.write(self._MAGIC)

            for item in items:
                tmp.write(self._U32.pack(len(item)))
                tmp.write(item)

            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()

            self._handle.close()
            os.replace(tmp.name, self._path)
        except BaseException:  # pragma: no cover
            tmp.close()
            if os.path.exists(tmp.name):
                os.remove(tmp.name)
            raise

        self._handle = open(self._path, mode=self._mode + "b")

        return

    @classmethod
    def _encode_str(cls, value: str) -> bytes:
        raw = value.encode("utf-8")
        return cls._U16.pack(len(raw)) + raw

    @classmethod
    def _read_str(cls, buf: bytes, offset: int) -> "tuple[str, int]":
        (length,) = cls._U16.unpack_from(buf, offset)
        offset += cls._U16.size
        return buf[offset : offset + length].decode("utf-8"), offset + length

    @classmethod
    def _encode_point(cls, point: Point) -> bytes:
        out = []

        if point._time is not None:
            t = point._time
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            micros = (t - cls._EPOCH) // timedelta(microseconds=1)
            out.append(cls._U8.pack(1))
            out.append(cls._I64.pack(micros))
        else:
            out.append(cls._U8.pack(0))

        out.append(cls._encode_str(point._measurement))

        out.append(cls._U16.pack(len(point._tags)))
        for key, tag_value in point._tags.items():
            out.append(cls._encode_str(key))
            if tag_value is None:
                out.append(cls._U8.pack(0))
            else:
                out.append(cls._U8.pack(1))
                out.append(cls._encode_str(tag_value))

        out.append(cls._U16.pack(len(point._fields)))
        for key, field_value in point._fields.items():
            out.append(cls._encode_str(key))
            if field_value is None:
                out.append(cls._U8.pack(0))
            else:
                out.append(cls._U8.pack(1))
                out.append(cls._F64.pack(float(field_value)))

        return b"".join(out)

    @classmethod
    def _decode_point(cls, buf: bytes) -> Point:
        offset = 0

        (flag,) = cls._U8.unpack_from(buf, offset)
        offset += cls._U8.size
        if flag:
            (micros,) = cls._I64.unpack_from(buf, offset)
            offset += cls._I64.size
            time: Optional[datetime] = cls._EPOCH + timedelta(
                microseconds=micros
            )
        else:
            time = None

        measurement, offset = cls._read_str(buf, offset)

        tags: Dict[str, Optional[str]] = {}
        (n,) = cls._U16.unpack_from(buf, offset)
        offset += cls._U16.size
        for _ in range(n):
            key, offset = cls._read_str(buf, offset)
            (flag,) = cls._U8.unpack_from(buf, offset)
            offset += cls._U8.size
            if flag:
                tag_value, offset = cls._read_str(buf, offset)
                tags[key] = tag_value
            else:
                tags[key] = None

        fields: Dict[str, Optional[float]] = {}
        (n,) = cls._U16.unpack_from(buf, offset)
        offset += cls._U16.size
        for _ in range(n):
            key, offset = cls._read_str(buf, offset)
            (flag,) = cls._U8.unpack_from(buf, offset)
            offset += cls._U8.size
            if flag:
                (field_value,) = cls._F64.unpack_from(buf, offset)
                offset += cls._F64.size
                fields[key] = field_value
            else:
                fields[key] = None

        point = Point()
        point._time = time
        point._measurement = measurement
        point._tags = tags
        point._fields = fields

        return point
