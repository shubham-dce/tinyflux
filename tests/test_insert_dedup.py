"""Tests for the 'on_duplicate' dedup/upsert modes on insert/insert_multiple."""

from datetime import datetime, timezone

import pytest

from tinyflux import Point, TinyFlux
from tinyflux.storages import CSVStorage, MemoryStorage

T0 = datetime(2023, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2023, 1, 1, 1, tzinfo=timezone.utc)


def _dbs(tmpdir):
    """Return one MemoryStorage-backed and one CSVStorage-backed DB."""
    mem_db = TinyFlux(storage=MemoryStorage)
    csv_db = TinyFlux(str(tmpdir.join("t.csv")), storage=CSVStorage)
    return [mem_db, csv_db]


def test_bad_input_raises(tmpdir):
    """Test on_duplicate rejects a bad mode and dedup rejects non-Points."""
    for db in _dbs(tmpdir):
        with pytest.raises(ValueError):
            db.insert(Point(time=T0), on_duplicate="nope")

        with pytest.raises(ValueError):
            db.insert_multiple([Point(time=T0)], on_duplicate="nope")

        with pytest.raises(TypeError):
            db.insert_multiple([{"not": "a point"}], on_duplicate="skip")


def test_default_behavior_unchanged(tmpdir):
    """Test insert with no on_duplicate arg - default append behavior."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, fields={"v": 1}))
        db.insert(Point(time=T0, fields={"v": 1}))
        assert len(db) == 2


def test_skip_single_insert(tmpdir):
    """Test on_duplicate='skip' on a single insert, duplicate and not."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))

        n = db.insert(
            Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
            on_duplicate="skip",
        )
        assert n == 0
        assert len(db) == 1
        assert db.all()[0].fields["v"] == 1

        n = db.insert(
            Point(time=T1, tags={"s": "1"}, fields={"v": 2}),
            on_duplicate="skip",
        )
        assert n == 1
        assert len(db) == 2


def test_skip_batch_first_wins(tmpdir):
    """Test 'skip' with a repeated identity inside one batch."""
    for db in _dbs(tmpdir):
        n = db.insert_multiple(
            [
                Point(time=T0, tags={"s": "1"}, fields={"v": 1}),
                Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
                Point(time=T1, tags={"s": "1"}, fields={"v": 3}),
            ],
            on_duplicate="skip",
        )

        assert n == 2
        assert len(db) == 2

        vals = sorted(p.fields["v"] for p in db.all())
        assert vals == [1, 3]


def test_skip_batch_existing_data(tmpdir):
    """Test 'skip' against Points already in storage, via insert_multiple."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))

        n = db.insert_multiple(
            [
                Point(time=T0, tags={"s": "1"}, fields={"v": 99}),
                Point(time=T1, tags={"s": "1"}, fields={"v": 2}),
            ],
            on_duplicate="skip",
        )

        assert n == 1
        assert len(db) == 2


def test_single_insert_raise(tmpdir):
    """Test on_duplicate='raise' on a single insert."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}))

        with pytest.raises(ValueError):
            db.insert(Point(time=T0, tags={"s": "1"}), on_duplicate="raise")

        assert len(db) == 1


def test_batch_raise_is_atomic(tmpdir):
    """Test 'raise' is atomic - nothing gets written if any dup is found."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}))

        with pytest.raises(ValueError):
            db.insert_multiple(
                [
                    Point(time=T1, tags={"s": "1"}),  # not a duplicate
                    Point(time=T0, tags={"s": "1"}),  # duplicate!
                ],
                on_duplicate="raise",
            )

        # The non-duplicate point must NOT have been written either.
        assert len(db) == 1


def test_raise_batch_duplicate(tmpdir):
    """Test 'raise' catches a duplicate that's within the batch itself."""
    for db in _dbs(tmpdir):
        with pytest.raises(ValueError):
            db.insert_multiple(
                [
                    Point(time=T0, tags={"s": "1"}),
                    Point(time=T0, tags={"s": "1"}),
                ],
                on_duplicate="raise",
            )

        assert len(db) == 0


def test_no_duplicates_succeeds(tmpdir):
    """Test 'raise' with no duplicates present."""
    for db in _dbs(tmpdir):
        n = db.insert_multiple(
            [
                Point(time=T0, tags={"s": "1"}),
                Point(time=T1, tags={"s": "1"}),
            ],
            on_duplicate="raise",
        )
        assert n == 2


def test_overwrite_single_insert(tmpdir):
    """Test 'overwrite' on a single insert, with and without a conflict."""
    for db in _dbs(tmpdir):
        n = db.insert(
            Point(time=T0, tags={"s": "1"}, fields={"v": 1}),
            on_duplicate="overwrite",
        )
        assert n == 1
        assert len(db) == 1

        n = db.insert(
            Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
            on_duplicate="overwrite",
        )
        assert n == 1
        assert len(db) == 1
        assert db.all()[0].fields["v"] == 2


def test_overwrite_batch_last_wins(tmpdir):
    """Test 'overwrite' with a repeated identity inside one batch."""
    for db in _dbs(tmpdir):
        n = db.insert_multiple(
            [
                Point(time=T0, tags={"s": "1"}, fields={"v": 1}),
                Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
            ],
            on_duplicate="overwrite",
        )

        assert n == 1
        assert len(db) == 1
        assert db.all()[0].fields["v"] == 2


def test_overwrite_batch_mixed(tmpdir):
    """Test 'overwrite' on a batch with both new and conflicting Points."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))

        n = db.insert_multiple(
            [
                Point(time=T0, tags={"s": "1"}, fields={"v": 99}),  # ow
                Point(time=T1, tags={"s": "1"}, fields={"v": 2}),  # new
            ],
            on_duplicate="overwrite",
        )

        assert n == 2
        assert len(db) == 2

        by_time = {p.time: p.fields["v"] for p in db.all()}
        assert by_time[T0] == 99
        assert by_time[T1] == 2


def test_overwrite_collapses_duplicates(tmpdir):
    """Test 'overwrite' collapsing duplicate rows that predate this feature."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 2}))
        assert len(db) == 2

        n = db.insert(
            Point(time=T0, tags={"s": "1"}, fields={"v": 3}),
            on_duplicate="overwrite",
        )

        assert n == 1
        assert len(db) == 1
        assert db.all()[0].fields["v"] == 3


def test_overwrite_preserves_others(tmpdir):
    """Test 'overwrite' leaves unrelated Points alone."""
    for db in _dbs(tmpdir):
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))
        db.insert(Point(time=T1, tags={"s": "2"}, fields={"v": 2}))

        db.insert(
            Point(time=T0, tags={"s": "1"}, fields={"v": 99}),
            on_duplicate="overwrite",
        )

        assert len(db) == 2
        other = [p for p in db.all() if p.tags["s"] == "2"][0]
        assert other.fields["v"] == 2


def test_point_identity_rules(tmpdir):
    """Test how point identity is determined for dedup."""
    for db in _dbs(tmpdir):
        # Missing tags are treated as an empty dict.
        db.insert(Point(time=T0, fields={"v": 1}))
        assert (
            db.insert(Point(time=T0, fields={"v": 2}), on_duplicate="skip") == 0
        )
        assert len(db) == 1
        db.remove_all()

        # Extra tags make it a different identity.
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))
        assert (
            db.insert(
                Point(time=T0, tags={"s": "1", "extra": "x"}, fields={"v": 2}),
                on_duplicate="skip",
            )
            == 1
        )
        assert len(db) == 2
        db.remove_all()

        # Different measurements are different identities.
        db.insert(Point(time=T0, measurement="m1", fields={"v": 1}))
        assert (
            db.insert(
                Point(time=T0, measurement="m2", fields={"v": 2}),
                on_duplicate="skip",
            )
            == 1
        )
        assert len(db) == 2
        db.remove_all()

        # Fields are not part of the identity.
        db.insert(Point(time=T0, tags={"s": "1"}, fields={"a": 1, "b": 2}))
        assert (
            db.insert(
                Point(time=T0, tags={"s": "1"}, fields={"c": 3}),
                on_duplicate="skip",
            )
            == 0
        )


def test_measurement_kwarg_before_identity(tmpdir):
    """Test the measurement kwarg is applied before the identity check."""
    for db in _dbs(tmpdir):
        n = db.insert(
            Point(time=T0, measurement="wrong", fields={"v": 1}),
            measurement="right",
            on_duplicate="skip",
        )
        assert n == 1
        assert db.all()[0].measurement == "right"


def test_point_with_no_time_set(tmpdir):
    """Test a Point() with no time set gets a default under dedup too."""
    for db in _dbs(tmpdir):
        n = db.insert(Point(), on_duplicate="skip")
        assert n == 1
        assert db.all()[0].time is not None


def test_dedup_auto_index_false(tmpdir):
    """Test dedup with auto_index=False."""
    db = TinyFlux(storage=MemoryStorage, auto_index=False)
    db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))

    n = db.insert(
        Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
        on_duplicate="skip",
    )
    assert n == 0
    assert len(db) == 1
    assert not db.index.valid

    n = db.insert(
        Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
        on_duplicate="overwrite",
    )
    assert n == 1
    assert db.all()[0].fields["v"] == 2


def test_dedup_after_manual_reindex(tmpdir):
    """Test a manual reindex() followed by a dedup insert, auto_index off.

    If someone reindexes by hand while auto_index is off, a dedup insert
    afterward should still leave the index invalid again, same as a
    plain insert would.
    """
    db = TinyFlux(storage=MemoryStorage, auto_index=False)
    db.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))
    db.reindex()
    assert db.index.valid

    db.insert(
        Point(time=T1, tags={"s": "2"}, fields={"v": 2}),
        on_duplicate="skip",
    )
    assert not db.index.valid


def test_overwrite_out_of_order(tmpdir):
    """Test an out-of-order 'overwrite' insert."""
    db = TinyFlux(storage=MemoryStorage)
    db.insert(Point(time=T1, tags={"s": "1"}, fields={"v": 1}))

    # Overwrite with an earlier timestamp than what's already indexed.
    # This hits the fast (plain-append) path since there's no conflicting
    # identity; an out-of-order point invalidates the index here exactly
    # like a normal out-of-order insert() would.
    db.insert(
        Point(time=T0, tags={"s": "2"}, fields={"v": 2}),
        on_duplicate="overwrite",
    )

    assert len(db) == 2
    assert not db.index.valid

    # A subsequent read transparently reindexes and returns everything.
    assert len(db.all()) == 2


def test_measurement_on_duplicate(tmpdir):
    """Test Measurement.insert()/insert_multiple() pass on_duplicate through."""
    db = TinyFlux(storage=MemoryStorage)
    m = db.measurement("m1")

    m.insert(Point(time=T0, tags={"s": "1"}, fields={"v": 1}))
    n = m.insert(
        Point(time=T0, tags={"s": "1"}, fields={"v": 2}),
        on_duplicate="skip",
    )
    assert n == 0

    n = m.insert_multiple(
        [
            Point(time=T1, tags={"s": "2"}, fields={"v": 1}),
            Point(time=T1, tags={"s": "2"}, fields={"v": 2}),
        ],
        on_duplicate="overwrite",
    )
    assert n == 1
    assert [p for p in m.all() if p.tags["s"] == "2"][0].fields["v"] == 2


def test_dedup_empty_cases(tmpdir):
    """Test dedup with an empty input, and against an empty database."""
    for db in _dbs(tmpdir):
        for mode in ("skip", "overwrite", "raise"):
            assert db.insert_multiple([], on_duplicate=mode) == 0

        n = db.insert(Point(time=T0, tags={"s": "1"}), on_duplicate="skip")
        assert n == 1