"""PyTest configuration and test fixtures."""

import pytest

from tinyflux.storages import BinaryStorage, CSVStorage, MemoryStorage


class CSVStorageWithCounters(CSVStorage):  # pragma: no cover
    """CSVStorage with some counters for read/write/append ops."""

    def __init__(self, *args, **kwargs):
        """Init this class."""
        super().__init__(*args, **kwargs)
        self.reindex_count = 0
        self.write_count = 0
        self.append_count = 0

    def append(self, points):
        """Append with counter."""
        self.append_count += 1
        return super().append(points)

    def _write(self, points):
        """Write with counter."""
        self.write_count += 1
        return super()._write(points)


class MemoryStorageWithCounters(MemoryStorage):  # pragma: no cover
    """MemoryStorage with some counters for read/write/append ops."""

    def __init__(self):
        """Init a MemoryStorage instance."""
        super().__init__()
        self.append_count = 0
        self.reindex_count = 0
        self.write_count = 0

    def append(self, points):
        """Append with counter."""
        self.append_count += 1
        return super().append(points)

    def _write(self, points):
        """Write with counter."""
        self.write_count += 1
        return super()._write(points)


class BinaryStorageWithCounters:  # pragma: no cover
    """BinaryStorage wrapper with some counters for read/write/append ops."""

    def __init__(self, *args, **kwargs):
        """Init this class."""
        self._storage = BinaryStorage(*args, **kwargs)
        self.reindex_count = 0
        self.write_count = 0
        self.append_count = 0

    def __getattr__(self, name):
        """Forward anything else to the real storage."""
        return getattr(self._storage, name)

    def append(self, points, *args, **kwargs):
        """Append with counter."""
        self.append_count += 1
        return self._storage.append(points, *args, **kwargs)

    def _write(self, points):
        """Write with counter."""
        self.write_count += 1
        return self._storage._write(points)

    def reset(self):
        """Reset storage and count the write."""
        self.write_count += 1
        return self._storage.reset()


@pytest.fixture
def binary_storage_with_counters():
    """Return a BinaryStorage class with counters for read/write/append."""
    return BinaryStorageWithCounters


@pytest.fixture
def mem_storage_with_counters():
    """Return a MemoryStorage class with counters for read/write/append."""
    return MemoryStorageWithCounters


@pytest.fixture
def csv_storage_with_counters():
    """Return a CSVStorage class with counters for read/write/append."""
    return CSVStorageWithCounters
