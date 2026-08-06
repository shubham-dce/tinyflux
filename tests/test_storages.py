"""Tests for the tinyflux.storages module."""

import csv
from datetime import datetime, timezone, timedelta
import os
import random
import re
import tempfile
from typing import Any

import pytest

from tinyflux import TinyFlux, Point
from tinyflux.queries import FieldQuery, TagQuery
from tinyflux.storages import BinaryStorage, CSVStorage, MemoryStorage, Storage

random.seed()


def test_csv_modes(tmpdir):
    """Test exceptions for read/write/append ops for CSV modes."""
    # Dummy db.
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)
    db.insert(Point())
    db.close()

    q = TagQuery().noop()
    p = Point()

    read_ops = [
        ("all", ()),
        ("contains", (q,)),
        ("count", (q,)),
        ("get", (q,)),
        ("get_field_keys", ()),
        ("get_field_values", ("",)),
        ("get_measurements", ()),
        ("get_tag_keys", ()),
        ("get_tag_values", ()),
        ("reindex", ()),
        ("search", (q,)),
    ]

    read_and_write_ops = [
        ("drop_measurement", ("_default",)),
        ("remove", (q,)),
        ("update", (q, None, "a")),
        ("update_all", (None, "a")),
    ]

    write_ops = [
        ("remove_all", ()),
    ]

    append_ops = [("insert", (p,)), ("insert_multiple", ([p],))]

    # Test read only.
    read_only_db = TinyFlux(path, auto_index=False, access_mode="r")
    assert read_only_db._storage.can_read

    for i, args in read_ops:
        read_only_db.__getattribute__(i)(*args)

    for i, args in read_and_write_ops + write_ops + append_ops:
        with pytest.raises(IOError):
            read_only_db.__getattribute__(i)(*args)

    # Test append only.
    append_only_db = TinyFlux(path, auto_index=False, access_mode="a")
    assert append_only_db._storage.can_append

    for i, args in read_ops + read_and_write_ops + write_ops:
        with pytest.raises(IOError):
            append_only_db.__getattribute__(i)(*args)

    for i, args in append_ops:
        append_only_db.__getattribute__(i)(*args)

    # Test write only.
    write_only_db = TinyFlux(path, auto_index=False, access_mode="w")
    assert write_only_db._storage.can_write

    for i, args in read_ops + read_and_write_ops:
        with pytest.raises(IOError):
            write_only_db.__getattribute__(i)(*args)

    for i, args in write_ops + append_ops:
        write_only_db.__getattribute__(i)(*args)


def test_csv_write_read(tmpdir):
    """Test basic read/write to CSV."""
    # Write contents
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    p = Point(time=datetime.now(timezone.utc), measurement="m")
    storage.append([storage._serialize_point(p)])

    # Verify contents
    assert [p] == storage.read()
    storage.close()


def test_csv_kwargs(tmpdir):
    """Test kwargs propagation."""
    dbfile = os.path.join(tmpdir, "test.csv")

    # Pass the 'delimiter' kwarg from csv module.
    db = TinyFlux(str(dbfile), delimiter="|")

    # Write contents.
    p1 = Point(
        time=datetime.now(timezone.utc),
        tags={"city": "los angeles"},
        fields={"temp_f": 71.2},
    )

    db.insert(p1)

    with open(dbfile) as file:
        data = file.read()

    assert re.fullmatch(
        r"[0-9-]{10}T[0-9.:]{8,}"
        r"\|_default"
        r"\|_tag_city\|los angeles"
        r"\|_field_temp_f\|71.2",
        data.strip(),
    )


def test_create_dirs():
    """Test creation of directories for DB path."""
    temp_dir = tempfile.gettempdir()

    while True:
        dbname = os.path.join(temp_dir, str(random.getrandbits(20)))
        if not os.path.exists(dbname):
            dbdir = dbname
            dbfile = os.path.join(dbdir, "db.json")
            break

    with pytest.raises(IOError):
        CSVStorage(dbfile)

    CSVStorage(dbfile, create_dirs=True).close()
    assert os.path.exists(dbfile)

    # Use create_dirs with already existing directory
    CSVStorage(dbfile, create_dirs=True).close()
    assert os.path.exists(dbfile)

    os.remove(dbfile)
    os.rmdir(dbdir)


def test_csv_invalid_directory():
    """Test invalid filepath."""
    with pytest.raises(FileNotFoundError):
        TinyFlux("/this/is/an/invalid/path/db.csv", storage=CSVStorage)


def test_in_memory_writes():
    """Test writing to MemoryStorage instances."""
    # Write contents
    storage = MemoryStorage()
    p1 = Point(
        time=datetime.now(timezone.utc),
        tags={
            "city": "los angeles",
            "neighborhood": "chinatown",
        },
        fields={"temp_f": 71.2},
    )

    storage._write([p1])

    # Verify contents
    assert storage.read() == [p1]

    other = MemoryStorage()
    other._write([])
    assert other.read() != storage.read()


def test_in_memory_close():
    """Test close method of MemoryStorage."""
    with TinyFlux(storage=MemoryStorage) as db:
        db.insert(
            Point(
                time=datetime.now(timezone.utc),
                tags={
                    "city": "los angeles",
                    "neighborhood": "chinatown",
                },
                fields={"temp_f": 71.2},
            )
        )

    # Invoke close.  It should not raise an error.
    db.close()


def test_subclassing_storage():
    """Test subclassing ABC Storage without defining abstract methods."""

    class MyStorage(Storage):
        pass

    with pytest.raises(TypeError):
        MyStorage()

    class MyStorage2(Storage):  # pragma: no cover
        """Dummy storage subclass."""

        def __iter__(self):
            """Iterate."""

        def __len__(self):
            """Len method."""

        def append(self, _):
            """Append method."""

        def read(self, _):
            """Read method."""

        def reset(self):
            """Reindex method."""

        def _deserialize_measurement(self, item):
            """Deserialize measurement."""
            ...

        def _deserialize_timestamp(self, item):
            """Deserialize timestamp."""
            ...

        def _deserialize_storage_item(self, item):
            """Deserialize storage."""
            ...

        def _serialize_point(
            self, point: Point, *args: Any, **kwargs: Any
        ) -> None:
            """Serialize Point."""
            ...

        def _swap_temp_with_primary(self) -> None:
            """Swap temp and primary storage."""
            ...

        def _write(self):
            """Write method."""

    # Make sure no exceptions are thrown.
    MyStorage2()


def test_read_and_insert_count(mem_storage_with_counters):
    """Test read/write counts after a sequence of read/write ops."""
    with TinyFlux(auto_index=True, storage=mem_storage_with_counters) as db:
        assert (
            db.storage.reindex_count == 0
            and db.storage.append_count == 0
            and db.storage.write_count == 0
        )

        # Reference to individual measurement.  No reads should be performed.
        _ = db.measurement(db.default_measurement_name)
        assert (
            db.storage.reindex_count
            == db.storage.append_count
            == db.storage.write_count
            == 0
        )

        # Get all points.
        db.all()
        assert (
            db.storage.reindex_count == 0
            and db.storage.append_count == 0
            and db.storage.write_count == 0
        )

        # Insert a point in-order
        db.insert(Point())
        assert (
            db.storage.reindex_count == 0
            and db.storage.append_count == 1
            and db.storage.write_count == 0
        )

        # Get all points.
        db.all()
        assert (
            db.storage.reindex_count == 0
            and db.storage.append_count == 1
            and db.storage.write_count == 0
        )

        # Insert a point in-order
        db.insert(Point())
        assert (
            db.storage.reindex_count == 0
            and db.storage.append_count == 2
            and db.storage.write_count == 0
        )

        # Get all points.
        db.all()
        assert (
            db.storage.reindex_count == 0
            and db.storage.append_count == 2
            and db.storage.write_count == 0
        )


def test_insert_out_of_time_order(tmpdir):
    """Test that insertions are append-only, regardless of timestamp."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path, storage=CSVStorage)

    t_past = datetime.now(timezone.utc) - timedelta(days=10)
    t_present = datetime.now(timezone.utc)
    t_future = datetime.now(timezone.utc) + timedelta(days=10)

    p_past = Point(time=t_past)
    p_present = Point(time=t_present)
    p_future = Point(time=t_future)

    db.insert(p_future)
    db.insert(p_present)
    db.insert(p_past)

    with open(path) as f:
        r = csv.reader(f)
        csv_data = [i for i in r]

    assert Point()._deserialize_from_list(csv_data[-1]).time == t_past
    assert Point()._deserialize_from_list(csv_data[-2]).time == t_present
    assert Point()._deserialize_from_list(csv_data[-3]).time == t_future


def test_connect_to_existing_csv(tmpdir, csv_storage_with_counters):
    """Test read/write counts for connecting to existing db with data."""
    # Some mock points.
    p1 = Point(time=datetime.now(timezone.utc) - timedelta(days=10))
    p2 = Point(time=datetime.now(timezone.utc))
    p3 = Point(time=datetime.now(timezone.utc) + timedelta(days=10))

    # Mock CSV store.  Insert points out of order.
    path = os.path.join(tmpdir, "test.csv")
    with open(path, "w") as f:
        w = csv.writer(f)
        w.writerow(p2._serialize_to_list())
        w.writerow(p1._serialize_to_list())

    # Init storage object.  No reads should be performed.
    storage = csv_storage_with_counters(path)
    assert storage.reindex_count == 0

    # Append a point.  No reads should be performed.
    storage.append([storage._serialize_point(p3)])
    assert storage.reindex_count == 0

    # Read without re-indexing.
    assert storage.read() == [p2, p1, p3]
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    storage.close()

    # Connect to empty CSV.
    path = os.path.join(tmpdir, "empty_test.csv")
    empty_storage = csv_storage_with_counters(path)
    assert empty_storage.reindex_count == 0

    empty_storage._write([])
    assert empty_storage.write_count == 1


def test_reindex_on_read_csv(tmpdir, csv_storage_with_counters):
    """Test multiple reads and the read/write/append counts for csv."""
    path = os.path.join(tmpdir, "test.csv")
    storage = storage = csv_storage_with_counters(path)

    # Some mock points.
    p1 = Point(time=datetime.now(timezone.utc) - timedelta(days=10))
    p2 = Point(time=datetime.now(timezone.utc))
    p3 = Point(time=datetime.now(timezone.utc) + timedelta(days=10))

    # First point in, should not change.
    storage.append([storage._serialize_point(p2)])
    assert storage.append_count == 1
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    # Insert a point from a previous time.
    storage.append([storage._serialize_point(p1)])
    assert storage.append_count == 2
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    # Insert a point from a previous time.
    storage.append([storage._serialize_point(p3)])
    assert storage.append_count == 3
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    # Read contents again.  Nothing should be written.
    storage.read()
    assert storage.append_count == 3
    assert storage.reindex_count == 0
    assert storage.write_count == 0


def test_reindex_on_read_memory(mem_storage_with_counters):
    """Test multiple reads and the read/write/append counts for memory."""
    storage = storage = mem_storage_with_counters()

    # Some mock points.
    p1 = Point(time=datetime.now(timezone.utc) - timedelta(days=10))
    p2 = Point(time=datetime.now(timezone.utc))
    p3 = Point(time=datetime.now(timezone.utc) + timedelta(days=10))

    # First point in, should not change.
    storage.append([p2])
    assert storage.append_count == 1
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    # Insert a point from a previous time.
    storage.append([p1])
    assert storage.append_count == 2
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    # Insert a point from a previous time.
    storage.append([p3])
    assert storage.append_count == 3
    assert storage.reindex_count == 0
    assert storage.write_count == 0

    # Read contents with re-indexing.
    storage.read()
    assert storage.append_count == 3
    assert storage.reindex_count == 0
    assert storage.write_count == 0


def test_multiple_appends(
    tmpdir, csv_storage_with_counters, mem_storage_with_counters
):
    """Test read/write counts for multiple appends in a row."""
    # Mock CSV empty. Insert points out of order.
    path = os.path.join(tmpdir, "test.csv")

    # Init storage object.  No reads should be performed.
    storage = csv_storage_with_counters(path)
    assert storage.reindex_count == 0

    # Append a bunch of points in-order. No reads should be performed.
    t = datetime.now(timezone.utc)

    for i in range(10):
        storage.append([storage._serialize_point(Point(time=t))])
        assert storage.append_count == i + 1
        assert storage.reindex_count == 0
        assert storage.write_count == 0

    storage.close()

    # Some mock points.
    p1 = Point(time=datetime.now(timezone.utc) - timedelta(days=10))
    p2 = Point(time=datetime.now(timezone.utc))

    # Mock CSV store.  Insert points out of order.
    path = os.path.join(tmpdir, "test.csv")
    with open(path, "w") as f:
        w = csv.writer(f)
        w.writerow(p2._serialize_to_list())
        w.writerow(p1._serialize_to_list())

    # Init storage object.  No reads should be performed.
    storage = csv_storage_with_counters(path)

    # Append a bunch of points in-order. No reads should be performed.
    for i in range(10):
        storage.append([storage._serialize_point(Point(time=t))])
        assert storage.append_count == i + 1
        assert storage.reindex_count == 0
        assert storage.write_count == 0

    storage.close()

    # Memory storage.
    storage = mem_storage_with_counters()

    # Append a bunch of points in-order. No reads should be performed.
    for i in range(10):
        storage.append([storage._serialize_point(Point(time=t))])
        assert storage.append_count == i + 1
        assert storage.reindex_count == 0
        assert storage.write_count == 0


def test_multiple_reads(
    tmpdir, csv_storage_with_counters, mem_storage_with_counters
):
    """Test read/write counts for multiple reads in a row."""
    # Mock CSV store.  Insert points in order.
    path = os.path.join(tmpdir, "test.csv")
    t = datetime.now(timezone.utc)

    with open(path, "w") as f:
        w = csv.writer(f)
        for _ in range(10):
            w.writerow(Point(time=t)._serialize_to_list())

    # Init storage object.  No reads should be performed.
    storage = csv_storage_with_counters(path)

    # Append a bunch of points in-order. No reads should be performed.
    for _ in range(5):
        storage.read()
        assert storage.reindex_count == 0
        assert storage.append_count == 0
        assert storage.write_count == 0

    storage.close()

    # Mock CSV store.  Insert points out-of-order.
    path = os.path.join(tmpdir, "test.csv")
    with open(path, "w") as f:
        w = csv.writer(f)
        for _ in range(10):
            w.writerow(Point(time=t)._serialize_to_list())
        w.writerow(
            Point(
                time=datetime.now(timezone.utc) - timedelta(days=365)
            )._serialize_to_list()
        )

    # Init storage object.  No reads should be performed.
    storage = csv_storage_with_counters(path)

    # Append a bunch of points in-order. No reads should be performed.
    for i in range(5):
        storage.read()
        assert storage.reindex_count == 0
        assert storage.append_count == 0
        assert storage.write_count == 0

    storage.close()

    # Memory storage.
    storage = mem_storage_with_counters()

    # Append a bunch of points in-order. No reads should be performed.
    for i in range(10):
        storage.append([Point(time=t)])

    for i in range(5):
        storage.read()
        assert storage.append_count == 10
        assert storage.reindex_count == 0
        assert storage.write_count == 0


def test_read_on_empty_file(tmpdir, csv_storage_with_counters):
    """Test read method on empty file."""
    path = os.path.join(tmpdir, "test.csv")

    # Init storage object.  No reads should be performed.
    storage = csv_storage_with_counters(path)

    # Read and assert empty list.
    assert storage.read() == []
    assert storage.read() == []


def test_deserialization(tmpdir):
    """Test deserialization methods."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path)

    t = datetime.now(timezone.utc)
    p = Point(time=t, measurement="a")
    db.insert(p)

    serialized_point = db.storage._serialize_point(p)

    assert db.storage._deserialize_measurement(serialized_point) == "a"
    assert db.storage._deserialize_timestamp(serialized_point) == t.replace(
        tzinfo=None
    )
    assert db.storage._deserialize_storage_item(serialized_point) == p

    db = TinyFlux(storage=MemoryStorage)

    db.insert(p)

    serialized_point = db.storage._serialize_point(p)

    assert db.storage._deserialize_measurement(serialized_point) == "a"
    assert db.storage._deserialize_timestamp(serialized_point) == t
    assert db.storage._deserialize_storage_item(serialized_point) == p


def test_flush_on_insert(tmpdir):
    """Test the flush_on_insert argument."""
    path = os.path.join(tmpdir, "test.csv")
    db = TinyFlux(path, flush_on_insert=True)
    assert db.storage._flush_on_insert
    p1 = Point()
    db.insert(p1)
    db.close()

    db = TinyFlux(path, flush_on_insert=False)
    assert not db.storage._flush_on_insert
    p2 = Point()
    db.insert(p2)
    assert db.all() == [p1, p2]


def test_write(tmpdir):
    """Test write method."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)
    t = datetime.now(timezone.utc)
    p1 = Point(time=t)

    storage._write([storage._serialize_point(p1)])
    assert storage.read() == [p1]


def test_temporary_storage(tmpdir):
    """Test the temporary storage component of Storage class."""
    path = os.path.join(tmpdir, "test.csv")
    storage = CSVStorage(path)

    # Exception should be thrown if temp storage not initialized.
    with pytest.raises(IOError):
        storage.append([], temporary=True)


def test_compact_key_prefixes(tmpdir):
    """Test compact keys option."""
    # Memory.
    m = MemoryStorage()
    p = Point(tags={"a": "aa"}, fields={"a": 1})
    assert (
        m._serialize_point(p, compact_key_prefixes=True)
        == m._serialize_point(p, compact_key_prefixes=False)
        == m._serialize_point(p)
        == p
    )

    # CSV.
    path = os.path.join(tmpdir, "test.csv")
    m = CSVStorage(path)
    assert m._serialize_point(
        p, compact_key_prefixes=True
    ) == p._serialize_to_list(compact_key_prefixes=True)
    assert m._serialize_point(
        p, compact_key_prefixes=False
    ) == p._serialize_to_list(compact_key_prefixes=False)


def test_binary_write_read(tmpdir):
    """Test basic read/write to binary storage."""
    path = os.path.join(tmpdir, "test.tinyflux")
    storage = BinaryStorage(path)
    p = Point(time=datetime.now(timezone.utc), measurement="m")
    storage.append([storage._serialize_point(p)])

    assert [p] == storage.read()
    storage.close()


def test_binary_write_direct(tmpdir):
    """Test _write with actual items."""
    path = os.path.join(tmpdir, "test.tinyflux")
    storage = BinaryStorage(path)

    p = Point(measurement="m")
    storage._write([storage._serialize_point(p)])
    storage.close()

    storage = BinaryStorage(path)

    assert len(storage) == 1
    assert len(storage.read()) == 1

    storage.close()


def test_binary_round_trip_types(tmpdir):
    """Test unicode, None tags/fields survive a reopen."""
    path = os.path.join(tmpdir, "test.tinyflux")

    p1 = Point(
        time=datetime(2020, 1, 1, tzinfo=timezone.utc),
        measurement="日本語",
        tags={"city": "LA", "none_tag": None},
        fields={"aqi": 112.0, "f": 1.5, "nf": None},
    )
    p2 = Point(measurement="m2", fields={"x": 2.0})

    db = TinyFlux(path, storage=BinaryStorage)
    db.insert_multiple([p1, p2])
    db.close()

    db = TinyFlux(path, storage=BinaryStorage)
    points = db.all()
    db.close()

    assert len(points) == 2
    assert points[0] == p1
    assert points[1].measurement == "m2"
    assert points[1].fields == {"x": 2.0}


def test_binary_serialization_helpers(tmpdir):
    """Test binary serialization helper methods."""
    path = os.path.join(tmpdir, "test.tinyflux")
    storage = BinaryStorage(path)

    naive = datetime(2021, 6, 1)
    point = Point(time=naive, measurement="m")

    body = storage._serialize_point(point)

    decoded = storage._deserialize_storage_item(body)

    assert storage._deserialize_measurement(body) == "m"
    assert storage._deserialize_timestamp(body) == naive.replace(
        tzinfo=timezone.utc
    )
    assert decoded.time == naive.replace(tzinfo=timezone.utc)
    assert decoded.measurement == "m"

    storage.close()


def test_binary_encode_decode_no_time():
    """Test encode/decode handles a point with no time."""
    p = Point()
    assert p.time is None

    body = BinaryStorage._encode_point(p)
    decoded = BinaryStorage._decode_point(body)

    assert decoded.time is None
    assert decoded.measurement == p.measurement


def test_binary_initially_empty(tmpdir):
    """Test _initially_empty flag on a fresh vs a populated file."""
    path = os.path.join(tmpdir, "test.tinyflux")

    db = TinyFlux(path, storage=BinaryStorage)
    assert db.storage._initially_empty
    db.insert(Point(measurement="m"))
    db.close()

    db = TinyFlux(path, storage=BinaryStorage)
    assert not db.storage._initially_empty
    assert len(db) == 1
    db.close()


def test_binary_update_and_remove(tmpdir):
    """Test update/remove persist correctly for binary storage."""
    path = os.path.join(tmpdir, "test.tinyflux")

    db = TinyFlux(path, storage=BinaryStorage)
    db.insert_multiple(
        [
            Point(measurement="m", tags={"city": "LA"}),
            Point(measurement="m", tags={"city": "SF"}),
        ]
    )
    db.update(TagQuery().city == "LA", tags={"city": "NY"})
    db.remove(TagQuery().city == "SF")
    db.close()

    db = TinyFlux(path, storage=BinaryStorage)
    points = db.all()
    assert len(points) == 1
    assert points[0].tags["city"] == "NY"
    db.close()


def test_binary_query_after_reopen(tmpdir):
    """Test querying against a binary store reopened from disk."""
    path = os.path.join(tmpdir, "test.tinyflux")

    db = TinyFlux(path, storage=BinaryStorage)
    db.insert_multiple(
        [
            Point(measurement="m", fields={"x": 1.0}),
            Point(measurement="m", fields={"x": 5.0}),
        ]
    )
    db.close()

    db = TinyFlux(path, storage=BinaryStorage)
    result = db.search(FieldQuery().x > 2.0)
    assert len(result) == 1
    db.close()


def test_binary_bad_file_raises(tmpdir):
    """Test that a non-tinyflux file raises ValueError on open."""
    path = os.path.join(tmpdir, "test.tinyflux")
    with open(path, "wb") as f:
        f.write(b"not a tinyflux file at all")

    with pytest.raises(ValueError):
        TinyFlux(path, storage=BinaryStorage)


def test_binary_empty_and_header_only_files(tmpdir):
    """Test opening a 0-byte file and a header-only file both work."""
    path = os.path.join(tmpdir, "empty.tinyflux")
    with open(path, "wb"):
        pass

    db = TinyFlux(path, storage=BinaryStorage)
    assert len(db) == 0
    db.close()

    path2 = os.path.join(tmpdir, "header_only.tinyflux")
    with open(path2, "wb") as f:
        f.write(BinaryStorage._MAGIC)

    db = TinyFlux(path2, storage=BinaryStorage)
    assert len(db) == 0
    db.close()


def test_binary_torn_write_is_skipped(tmpdir):
    """Test that an interrupted write doesn't break reads.

    A truncated trailing record should be skipped, not corrupt the rest.
    """
    path = os.path.join(tmpdir, "test.tinyflux")

    db = TinyFlux(path, storage=BinaryStorage)
    db.insert(Point(measurement="m", fields={"x": 1.0}))
    db.close()

    # simulate a crash mid-append: a length prefix with nothing after it
    with open(path, "ab") as f:
        f.write(BinaryStorage._U32.pack(999))

    db = TinyFlux(path, storage=BinaryStorage)
    assert len(db) == 1
    db.close()


def test_binary_smaller_than_csv(tmpdir):
    """Test binary storage takes up less disk space than CSV.

    Same points inserted into both, binary file should end up smaller.
    """
    points = [
        Point(
            time=datetime(2020, 1, 1, tzinfo=timezone.utc),
            measurement="m",
            tags={"city": "LA", "unit": "c"},
            fields={"aqi": 112.0},
        )
        for _ in range(500)
    ]

    csv_path = os.path.join(tmpdir, "db.csv")
    bin_path = os.path.join(tmpdir, "db.tinyflux")

    db = TinyFlux(csv_path, storage=CSVStorage)
    db.insert_multiple(points)
    db.close()

    db = TinyFlux(bin_path, storage=BinaryStorage)
    db.insert_multiple(points)
    db.close()

    assert os.path.getsize(bin_path) < os.path.getsize(csv_path)


def test_binary_create_dirs(tmpdir):
    """Test create_dirs makes missing parent directories."""
    path = os.path.join(tmpdir, "nested", "dir", "db.tinyflux")

    db = TinyFlux(path, storage=BinaryStorage, create_dirs=True)
    db.insert(Point(measurement="m"))
    db.close()

    assert os.path.exists(path)


def test_binary_append_write_counters(tmpdir, binary_storage_with_counters):
    """Test append/write counters for binary storage."""
    path = os.path.join(tmpdir, "test.tinyflux")

    db = TinyFlux(path, auto_index=True, storage=binary_storage_with_counters)
    db.insert(Point(measurement="m"))
    assert db.storage.append_count == 1
    assert db.storage.write_count == 0

    db.remove_all()
    assert db.storage.write_count == 1

    db.close()


def test_binary_can_append_read_write_checks(tmpdir):
    """Test can_append/can_read/can_write raise for disallowed modes."""
    path = os.path.join(tmpdir, "test.tinyflux")
    BinaryStorage(path).close()  # create the file first

    read_only = BinaryStorage(path, access_mode="r")
    with pytest.raises(IOError):
        read_only.can_append
    with pytest.raises(IOError):
        read_only.can_write
    assert read_only.can_read
    read_only.close()

    write_only = BinaryStorage(path, access_mode="w")
    with pytest.raises(IOError):
        write_only.can_read
    assert write_only.can_append
    assert write_only.can_write
    write_only.close()


def test_binary_temporary_storage_lifecycle(tmpdir):
    """Test temporary storage initialization and cleanup."""
    path = os.path.join(tmpdir, "test.tinyflux")
    storage = BinaryStorage(path)

    # Temporary appends should fail until initialized.
    with pytest.raises(IOError):
        storage.append([b"whatever"], temporary=True)

    storage._swap_temp_with_primary()

    storage._init_temp_storage()
    temp_path = storage._temp_path

    assert temp_path is not None
    assert os.path.exists(temp_path)

    storage._cleanup_temp_storage()

    assert storage._temp_handle is None
    assert storage._temp_path is None
    assert not os.path.exists(temp_path)

    storage.close()
