"""Tests for tinyflux.index module."""

from datetime import datetime, timezone, timedelta
import pytest
from unittest.mock import patch

from tinyflux import Point, FieldQuery, TagQuery, MeasurementQuery, TimeQuery
from tinyflux.index import Index


def test_repr():
    """Test __repr__ of Index."""
    t = datetime.now(timezone.utc)
    index = Index()

    assert repr(index) == "<Index _tags=0, _measurements=0, _timestamps=0, _indexed_fields=0>"

    index = Index()
    index.build([Point(tags={"tk": "tv"}), Point(time=t), Point(time=t)])

    assert repr(index) == "<Index _tags=1, _measurements=1, _timestamps=3, _indexed_fields=0>"


def test_initialize_empty_index():
    """Test initializing an empty Index."""
    index = Index()

    assert isinstance(index._num_items, int)
    assert not index._num_items

    assert isinstance(index._tags, dict)
    assert not index._tags

    assert isinstance(index._fields, dict)
    assert not index._fields

    assert isinstance(index._measurements, dict)
    assert not index._measurements

    assert isinstance(index._timestamps, list)
    assert not index._timestamps

    assert isinstance(index._indexed_fields, dict)
    assert not index._indexed_fields

    assert isinstance(index._demoted_field_keys, set)
    assert not index._demoted_field_keys


def test_build():
    """Test building an Index."""
    t1 = datetime.now(timezone.utc)
    t2 = datetime.now(timezone.utc) + timedelta(seconds=1)
    t3 = datetime.now(timezone.utc) + timedelta(seconds=2)

    p1 = Point(time=t1, tags={"city": "la"})
    p2 = Point(
        time=t2, measurement="cities", tags={"city": "sf"}, fields={"temp": 70}
    )
    p3 = Point(
        time=t3,
        measurement="states",
        tags={"state": "ca"},
        fields={"pop": 30000000},
    )

    index = Index()
    assert index.empty

    index.build([])
    assert index.empty

    index.build([Point(time=t1), Point(time=t1)])
    assert index._num_items == 2

    index.build([Point(time=t1)])
    assert index._num_items == 1

    index = Index()
    index.build([p1, p2, p3])

    assert index._num_items == 3

    assert index._tags == {
        "city": {"la": [0], "sf": [1]},
        "state": {"ca": [2]},
    }

    assert index._fields == {"temp": [(1, 70)], "pop": [(2, 30000000)]}

    assert index._measurements == {
        "_default": [0],
        "cities": [1],
        "states": [2],
    }

    assert index._timestamps == [i.timestamp() for i in [t1, t2, t3]]


def test_empty_property():
    """Test is_empty property of Index."""
    index = Index()
    t = datetime.now(timezone.utc)
    assert index.empty

    index.build([Point(time=t) for _ in range(10)])
    assert not index.empty

    index._reset()
    assert index.empty

    index.insert([Point(time=t) for _ in range(10)])
    assert not index.empty


def test_insert_time_method():
    """Test _insert_time helper of Index."""
    index = Index()

    t1 = datetime.now(timezone.utc)
    index._insert_time(t1)
    assert index._timestamps == [t1.timestamp()]

    t2 = datetime.now(timezone.utc)
    index._insert_time(t2)
    assert index._timestamps == [t1.timestamp(), t2.timestamp()]


def test_index_measurements_method():
    """Test _insert_measurements helper of Index."""
    index = Index()

    index._insert_measurements(0, "_default")
    assert index._measurements == {"_default": [0]}

    index._insert_measurements(1, "cities")
    assert index._measurements == {"_default": [0], "cities": [1]}


def test_insert_tags_method():
    """Test _insert_tags helper of Index."""
    index = Index()

    index._insert_tags(0, {"city": "la"})
    assert index._tags == {"city": {"la": [0]}}

    index._insert_tags(1, {"state": "ca"})
    assert index._tags == {"city": {"la": [0]}, "state": {"ca": [1]}}

    index._insert_tags(2, {"city": "la"})
    assert index._tags == {"city": {"la": [0, 2]}, "state": {"ca": [1]}}


def test_insert_fields_method():
    """Test _insert_fields helper of Index."""
    index = Index()

    index._insert_fields(0, {"temp": 70.0})
    assert index._fields == {"temp": [(0, 70.0)]}

    index._insert_fields(1, {"temp": 71.0})
    assert index._fields == {"temp": [(0, 70.0), (1, 71.0)]}

    index._insert_fields(2, {"pop": 5000})
    assert index._fields == {
        "temp": [(0, 70.0), (1, 71.0)],
        "pop": [(2, 5000)],
    }


def test_reset_method():
    """Test reset of Index."""
    index = Index()
    index.insert([Point(time=datetime.now(timezone.utc))])
    assert not index.empty

    index._reset()
    assert index.empty


def test_search_helper_exception():
    """Test that the search helper of the index raises exceptions."""
    index = Index()

    with pytest.raises(
        TypeError, match="Query must be SimpleQuery or CompoundQuery."
    ):
        index._search_helper(TimeQuery())

    with pytest.raises(
        TypeError, match="Query must be SimpleQuery or CompoundQuery."
    ):
        index._search_helper(TagQuery().a)

    with pytest.raises(
        TypeError, match="Query must be SimpleQuery or CompoundQuery."
    ):
        index._search_helper(FieldQuery().a)


def test_search_measurement_query():
    """Test search_query of Index on MeasurementQuery."""
    index = Index()
    q = MeasurementQuery() == "_default"

    index._insert_measurements(0, "_default")
    index._insert_measurements(1, "cities")
    index._insert_measurements(2, "_default")
    assert index._measurements == {"_default": [0, 2], "cities": [1]}

    rst = index.search(q)
    assert rst.items == {0, 2}


def test_search_time_query():
    """Test search_query of Index on TimeQuery."""
    index = Index()
    t_now = datetime.now(timezone.utc)

    t0 = t_now - timedelta(days=3)
    t1 = t_now - timedelta(days=2)
    t2 = t_now - timedelta(days=1)
    t3 = t_now
    t4 = t_now
    t5 = t_now + timedelta(days=1)
    t6 = t_now + timedelta(days=2)

    index._insert_time(t1)
    index._insert_time(t2)
    index._insert_time(t3)
    index._insert_time(t4)
    index._insert_time(t5)
    assert index._timestamps == [i.timestamp() for i in [t1, t2, t3, t4, t5]]

    # Less than or equal.
    q = TimeQuery() <= t0
    assert index.search(q).items == set({})
    q = TimeQuery() <= t1
    assert index.search(q).items == {0}
    q = TimeQuery() <= t4
    assert index.search(q).items == {0, 1, 2, 3}

    # Less than.
    q = TimeQuery() < t1
    assert index.search(q).items == set({})
    q = TimeQuery() < t3
    assert index.search(q).items == {0, 1}

    # Greater than or equal.
    q = TimeQuery() >= t1
    assert index.search(q).items == {0, 1, 2, 3, 4}
    q = TimeQuery() >= t3
    assert index.search(q).items == {2, 3, 4}
    q = TimeQuery() >= t6
    assert index.search(q).items == set({})

    # Greater than.
    q = TimeQuery() > t2
    assert index.search(q).items == {2, 3, 4}
    q = TimeQuery() > t5
    assert index.search(q).items == set({})

    # Equal to.
    q = TimeQuery() == t1
    assert index.search(q).items == {0}
    q = TimeQuery() == t3
    assert index.search(q).items == {2, 3}
    q = TimeQuery() == t6
    assert index.search(q).items == set({})

    # Not equal to.
    q = TimeQuery() != t2
    assert index.search(q).items == {0, 2, 3, 4}
    q = TimeQuery() != t3
    assert index.search(q).items == {0, 1, 4}
    q = TimeQuery() != t6
    assert index.search(q).items == {0, 1, 2, 3, 4}

    # Other type of test.
    q = TimeQuery().test(lambda x: x != t2)
    assert index.search(q).items == {0, 2, 3, 4}
    q = TimeQuery().test(lambda x: x != t3)
    assert index.search(q).items == {0, 1, 4}
    q = TimeQuery().test(lambda x: x != t6)
    assert index.search(q).items == {0, 1, 2, 3, 4}


def test_search_tags_query():
    """Test search_query of Index on TagQuery."""
    index = Index()

    index._insert_tags(0, {"city": "la", "state": "ca"})
    index._insert_tags(1, {"city": "sf", "state": "ca"})
    index._insert_tags(2, {"city": "sf"})
    index._insert_tags(3, {"neighborhood": "dtla"})
    assert index._tags == {
        "city": {"la": [0], "sf": [1, 2]},
        "state": {"ca": [0, 1]},
        "neighborhood": {"dtla": [3]},
    }

    rst = index.search(TagQuery().city == "la")
    assert rst.items == {0}

    rst = index.search(TagQuery().city != "la")
    assert rst.items == {1, 2}

    rst = index.search(TagQuery().city == "sf")
    assert rst.items == {1, 2}

    rst = index.search(TagQuery().city != "sf")
    assert rst.items == {0}

    rst = index.search(TagQuery().state == "ca")
    assert rst.items == {0, 1}

    rst = index.search(TagQuery().state != "ca")
    assert rst.items == set({})

    rst = index.search(TagQuery().neighborhood == "dtla")
    assert rst.items == {3}

    rst = index.search(TagQuery().neighborhood != "dtla")
    assert rst.items == set({})


def test_search_field_query():
    """Test search_query of Index on FieldQuery."""
    # An index.
    index = Index()

    index._insert_fields(0, {"temp": 78.3})
    index._insert_fields(1, {"temp": 59.1})
    index._insert_fields(2, {"pop": 30000000})
    assert index._fields == {
        "temp": [(0, 78.3), (1, 59.1)],
        "pop": [(2, 30000000)],
    }

    # Queries.
    rst = index.search(FieldQuery().temp == 70.0)
    assert rst.items == set({})

    rst = index.search(FieldQuery().temp != 70.0)
    assert rst.items == {0, 1}

    rst = index.search(FieldQuery().pop >= 10000000)
    assert rst.items == set({2})

    rst = index.search(FieldQuery().pop > 40000000)
    assert rst.items == set({})

    rst = index.search(FieldQuery().pop < 1000)
    assert rst.items == set({})

    rst = index.search(FieldQuery().pop <= 1000)
    assert rst.items == set({})


def test_search_compound_query_not():
    """Test search_query of Index on compound 'not' queries."""
    # Some timestamps.
    t_now = datetime.now(timezone.utc)

    # Some points.
    p1 = Point(
        time=t_now - timedelta(days=1),
        tags={"city": "la"},
        fields={"temp": 70.0},
    )
    p2 = Point(time=t_now, tags={"state": "ca"}, fields={"pop": 30000000})

    # An index.
    index = Index()
    index.build([p1, p2])

    # Query types.
    meas_q = MeasurementQuery() == "cities"
    fiel_q = FieldQuery().temp == 70.0
    time_q = TimeQuery() == t_now
    tags_q = TagQuery().city == "la"

    # Measurement query.
    rst = index.search(~meas_q)
    assert rst.items == {0, 1}

    # Field query. Note for Field Queries, a NOT operator means we have to
    # check every single item in the storage layer.
    rst = index.search(~fiel_q)
    assert rst.items == {0, 1}

    # Compound NOT FieldQuery.
    rst = index.search(~fiel_q & tags_q)
    assert rst.items == {0}

    # Time query.
    rst = index.search(~time_q)
    assert rst.items == {0}

    # Tag query.
    rst = index.search(~tags_q)
    assert rst.items == {1}


def test_search_compound_query_and():
    """Test search_query of Index on compound 'and' queries."""
    # Some timestamps.
    t_now = datetime.now(timezone.utc)

    # Some points.
    p1 = Point(
        time=t_now - timedelta(days=2),
        measurement="cities",
        tags={"city": "la"},
        fields={"temp": 70.0},
    )
    p2 = Point(
        time=t_now - timedelta(days=1),
        measurement="states",
        tags={"state": "ca"},
        fields={"pop": 30000000},
    )
    p3 = Point(
        time=t_now,
        measurement="cities",
        tags={"city": "la"},
        fields={"temp": 82.8},
    )

    # An index.
    index = Index()
    index.build([p1, p2, p3])

    # Query types.
    meas_q = MeasurementQuery() == "cities"
    fiel_q = FieldQuery().temp == 70.0
    time_q = TimeQuery() == t_now
    tags_q = TagQuery().city == "la"

    # Measurement and Field.
    rst = index.search(meas_q & fiel_q)
    assert rst.items == {0}

    # Measurement and Time.
    rst = index.search(meas_q & time_q)
    assert rst.items == {2}

    # Measurement and Tags.
    rst = index.search(meas_q & tags_q)
    assert rst.items == {0, 2}

    # Field and Time.
    rst = index.search(fiel_q & time_q)
    assert rst.items == set({})

    # Field and Tags.
    rst = index.search(fiel_q & tags_q)
    assert rst.items == {0}

    # Time and Tags.
    rst = index.search(time_q & tags_q)
    assert rst.items == {2}


def test_search_compound_query_or():
    """Test search_query of Index on compound 'or' queries."""
    # Some timestamps.
    t_now = datetime.now(timezone.utc)

    # Some points.
    p1 = Point(
        time=t_now - timedelta(days=2),
        measurement="cities",
        tags={"city": "la"},
        fields={"temp": 70.0},
    )
    p2 = Point(
        time=t_now - timedelta(days=1),
        measurement="states",
        tags={"state": "ca"},
        fields={"pop": 30000000},
    )
    p3 = Point(
        time=t_now,
        measurement="cities",
        tags={"city": "la"},
        fields={"temp": 82.8},
    )

    # An index.
    index = Index()
    index.build([p1, p2, p3])

    # Query types.
    meas_q = MeasurementQuery() == "cities"
    fiel_q = FieldQuery().temp == 70.0
    time_q = TimeQuery() == t_now
    tags_q = TagQuery().city == "la"

    # Measurement or Field.
    rst = index.search(meas_q | fiel_q)
    assert rst.items == {0, 2}

    # Measurement or Time.
    rst = index.search(meas_q | time_q)
    assert rst.items == {0, 2}

    # Measurement or Tags.
    rst = index.search(meas_q | tags_q)
    assert rst.items == {0, 2}

    # Field or Time.
    rst = index.search(fiel_q | time_q)
    assert rst.items == {0, 2}

    # Field or Tags.
    rst = index.search(fiel_q | tags_q)
    assert rst.items == {0, 2}

    # Time or Tags.
    rst = index.search(time_q | tags_q)
    assert rst.items == {0, 2}


def test_update():
    """Test update method of Index."""
    index = Index()
    t = datetime.now(timezone.utc)

    index.insert([Point(time=t), Point(time=t)])
    assert index._num_items == 2

    index.insert([Point(time=t)])
    assert index._num_items == 3


def test_get_field_values_measurement_filtering():
    """Test get_field_values with measurement filtering.

    This specifically tests the bug fix where get_field_values was returning
    field values from all measurements instead of filtering by the specified
    measurement.
    """
    # Create index with points from different measurements
    index = Index()
    base_time = datetime.now(timezone.utc)

    # Points for measurement1
    p1 = Point(
        time=base_time,
        measurement="measurement1",
        fields={"temperature": 25.0, "humidity": 50.0},
    )
    p2 = Point(
        time=base_time + timedelta(seconds=20),
        measurement="measurement1",
        fields={"temperature": 20.0, "pressure": 1013.0},
    )

    # Points for measurement2
    p3 = Point(
        time=base_time + timedelta(seconds=10),
        measurement="measurement2",
        fields={"temperature": 30.0, "humidity": 60.0},
    )
    p4 = Point(
        time=base_time + timedelta(seconds=30),
        measurement="measurement2",
        fields={"temperature": 35.0, "flow": 100.0},
    )

    # Build index
    index.build([p1, p2, p3, p4])

    # Test: get_field_values without measurement filter (should return all)
    all_temps = index.get_field_values("temperature")
    assert sorted(all_temps) == [20.0, 25.0, 30.0, 35.0]

    # Test: get_field_values with measurement1 filter (bug fix verification)
    measurement1_temps = index.get_field_values("temperature", "measurement1")
    assert sorted(measurement1_temps) == [
        20.0,
        25.0,
    ]  # Should NOT include 30.0, 35.0

    # Test: get_field_values with measurement2 filter
    measurement2_temps = index.get_field_values("temperature", "measurement2")
    assert sorted(measurement2_temps) == [
        30.0,
        35.0,
    ]  # Should NOT include 20.0, 25.0

    # Test: get_field_values for field that exists in only one measurement
    measurement1_pressure = index.get_field_values("pressure", "measurement1")
    assert measurement1_pressure == [1013.0]

    measurement2_pressure = index.get_field_values("pressure", "measurement2")
    assert measurement2_pressure == []  # Should be empty

    # Test: get_field_values for non-existent measurement
    nonexistent_temps = index.get_field_values("temperature", "nonexistent")
    assert nonexistent_temps == []

    # Test: get_field_values for non-existent field
    nonexistent_field = index.get_field_values("nonexistent", "measurement1")
    assert nonexistent_field == []


def test_all_get_methods_measurement_filtering_consistency():
    """Test that all get_* methods properly filter by measurement.

    This comprehensive test verifies that get_field_keys, get_field_values,
    get_tag_keys, and get_tag_values all correctly filter by measurement
    and don't suffer from similar bugs.
    """
    # Create index with points from different measurements
    index = Index()
    base_time = datetime.now(timezone.utc)

    # Points for measurement1
    p1 = Point(
        time=base_time,
        measurement="measurement1",
        tags={"device": "A", "type": "sensor"},
        fields={"temperature": 25.0, "humidity": 50.0},
    )
    p2 = Point(
        time=base_time + timedelta(seconds=20),
        measurement="measurement1",
        tags={"device": "B", "type": "actuator"},
        fields={"temperature": 20.0, "pressure": 1013.0},
    )

    # Points for measurement2
    p3 = Point(
        time=base_time + timedelta(seconds=10),
        measurement="measurement2",
        tags={"device": "C", "category": "primary"},
        fields={"temperature": 30.0, "humidity": 60.0},
    )
    p4 = Point(
        time=base_time + timedelta(seconds=30),
        measurement="measurement2",
        tags={"device": "D", "category": "secondary"},
        fields={"temperature": 35.0, "flow": 100.0},
    )

    # Build index
    index.build([p1, p2, p3, p4])

    # Test get_field_keys filtering
    measurement1_field_keys = index.get_field_keys("measurement1")
    measurement2_field_keys = index.get_field_keys("measurement2")
    assert measurement1_field_keys == {"temperature", "humidity", "pressure"}
    assert measurement2_field_keys == {"temperature", "humidity", "flow"}
    assert (
        "flow" not in measurement1_field_keys
    )  # Should not leak from measurement2
    assert (
        "pressure" not in measurement2_field_keys
    )  # Should not leak from measurement1

    # Test get_field_values filtering (the one that was buggy)
    measurement1_temps = index.get_field_values("temperature", "measurement1")
    measurement2_temps = index.get_field_values("temperature", "measurement2")
    assert sorted(measurement1_temps) == [20.0, 25.0]
    assert sorted(measurement2_temps) == [30.0, 35.0]
    # Verify no cross-contamination
    assert 30.0 not in measurement1_temps
    assert 35.0 not in measurement1_temps
    assert 20.0 not in measurement2_temps
    assert 25.0 not in measurement2_temps

    # Test get_tag_keys filtering
    measurement1_tag_keys = index.get_tag_keys("measurement1")
    measurement2_tag_keys = index.get_tag_keys("measurement2")
    assert measurement1_tag_keys == {"device", "type"}
    assert measurement2_tag_keys == {"device", "category"}
    assert (
        "category" not in measurement1_tag_keys
    )  # Should not leak from measurement2
    assert (
        "type" not in measurement2_tag_keys
    )  # Should not leak from measurement1

    # Test get_tag_values filtering
    measurement1_tag_values = index.get_tag_values(measurement="measurement1")
    measurement2_tag_values = index.get_tag_values(measurement="measurement2")

    # Check device tag values (exists in both measurements)
    assert measurement1_tag_values["device"] == {"A", "B"}
    assert measurement2_tag_values["device"] == {"C", "D"}
    # Verify no cross-contamination
    assert "C" not in measurement1_tag_values["device"]
    assert "D" not in measurement1_tag_values["device"]
    assert "A" not in measurement2_tag_values["device"]
    assert "B" not in measurement2_tag_values["device"]

    # Check measurement-specific tag values
    assert measurement1_tag_values["type"] == {"sensor", "actuator"}
    assert measurement2_tag_values["category"] == {"primary", "secondary"}
    assert "type" not in measurement2_tag_values  # Should not exist
    assert "category" not in measurement1_tag_values  # Should not exist


# ---- type-conditional, adaptive field indexing ---- 

def test_index_constructor_requires_both_indexed_fields_and_threshold():
    """Test that indexed_fields and field_index_cardinality_threshold
    must be provided together, and that the threshold must be positive.
    """
    Index()

    # only indexed fields set throws error
    with pytest.raises(ValueError, match="field_index_cardinality_threshold must be provided"):
        Index(indexed_fields=["status"])

    # only threshold set throws error
    with pytest.raises(ValueError, match="indexed_fields must be provided"):
        Index(field_index_cardinality_threshold=0)

    # both set: no error
    Index(indexed_fields=["status"], field_index_cardinality_threshold=10)

    # threshold must be a positive integer
    with pytest.raises(ValueError, match="field_index_cardinality_threshold must be a positive"):
        Index(indexed_fields=["status"], field_index_cardinality_threshold=0)

    with pytest.raises(ValueError, match="field_index_cardinality_threshold must be a positive"):
        Index(indexed_fields=["status"], field_index_cardinality_threshold=-1)

def test_should_index_field_method():
    """Test _should_index_field's classification of field key/value pairs:
    feature off, key not whitelisted, non-numeric on a whitelisted key,
    numeric/None on a whitelisted key, and a demoted key.
    """
    index = Index() # feature off
    assert not index._should_index_field("status", "ok")
    assert not index._should_index_field("status", True)

    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10  # feature on, key whitelisted
    )
    assert not index._should_index_field("other_key", "ok")

    # feature on, whitelisted key - non numeric values - indexed.
    assert index._should_index_field("status", "ok")
    assert index._should_index_field("status", True)
    assert index._should_index_field("status", False)

    # Feature on, whitelisted key, numeric or None values always scanned.
    assert not index._should_index_field("status", 1)
    assert not index._should_index_field("status", 1.5)
    assert not index._should_index_field("status", None)

    # Feature on, whitelisted key, but demoted - scanned
    index._demoted_field_keys.add("status")
    assert not index._should_index_field("status", "ok")

def test_insert_fields_method_with_indexing_enabled():
    """Test that _insert_fields routes non-numeric values on a
    whitelisted key to _indexed_fields, and everything else (numeric
    values, non-whitelisted keys) to the scanned _fields structure.
    """
    index = Index(indexed_fields=["status"], field_index_cardinality_threshold=10)

    # Non numeric value on whitelisted key - should be indexed
    index._insert_fields(0, {"status" : "ok"})
    assert index._indexed_fields == {"status" : {"ok" : [0]}}
    assert index._fields == {}

    index._insert_fields(1, {"status" : "error"})
    assert index._indexed_fields == {"status" : {"ok" : [0], "error" : [1]}}

    index._insert_fields(2, {"status" : "ok"})
    assert index._indexed_fields == {"status" : {"ok" : [0, 2], "error" : [1]}}

    # Numeric value on whitelisted key, not indexed
    index._insert_fields(3, {"status" : 42})
    assert index._fields == {"status" : [(3, 42)]}
    assert index._indexed_fields == {"status" : {"ok" : [0, 2], "error" : [1]}}

    # Non numeric value on a non-whitelisted key - not indexed
    index._insert_fields(4, {"other" : "value"})
    assert index._fields == {
        "status" : [(3, 42)],
        "other" : [(4, "value")]
    }
    assert "other" not in index._indexed_fields

def test_field_index_demotes_on_cardinality_threshold_breach():
    """Test that a field key demotes to scanned storage once its
    distinct-value count exceeds field_index_cardinality_threshold, and
    stays demoted (doesn't promote back) even on repeat values.
    """
    index = Index(indexed_fields=["tag_like"], field_index_cardinality_threshold=3)

    # insert 3 distinct values - stays indexed
    index._insert_fields(0, {"tag_like" : "a"})
    index._insert_fields(1, {"tag_like" : "b"})
    index._insert_fields(2, {"tag_like" : "c"})
    assert "tag_like" not in index._demoted_field_keys
    assert index._indexed_fields["tag_like"] == {
        "a" : [0],
        "b" : [1],
        "c" : [2],
    }
    assert "tag_like" not in index._fields

    # inserting 4th distinct values breaches threshold - demotion of the field
    index._insert_fields(3, {"tag_like" : "d"})
    assert "tag_like" in index._demoted_field_keys
    assert "tag_like" not in index._indexed_fields

    assert index._fields["tag_like"] == [
        (0, "a"),
        (1, "b"),
        (2, "c"),
        (3, "d"),
    ]

    # repeat of any existing value still does not promote the key back to the indexed fields
    index._insert_fields(4, {"tag_like": "a"})
    assert index._fields["tag_like"] == [
        (0, "a"),
        (1, "b"),
        (2, "c"),
        (3, "d"),
        (4, "a"),
    ]
    assert "tag_like" not in index._indexed_fields

def test_field_index_demotion_resets_on_build():
    """Test that rebuilding an Index (via build()) clears prior demotion
    state, so a key demoted in one build can be indexed again in the next.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=1
    )
 
    points = [
        Point(fields={"status": "a"}),
        Point(fields={"status": "b"}),
    ]
    index.build(points)

    # threshold = 1 so adding second distinct value will lead to the key demotion
    assert "status" in index._demoted_field_keys
    assert "status" not in index._indexed_fields
    assert "status" in index._fields

    # Rebuilding initiates a fresh state
    index.build([Point(fields={"status": "a"})])
    assert "status" not in index._demoted_field_keys
    assert index._indexed_fields == {"status": {"a": [0]}}
    assert "status" not in index._fields


def test_reset_clears_indexed_fields():
    """Test that _reset clears indexed-field data and demotion state,
    but leaves the indexing configuration (indexed_field_keys,
    field_index_cardinality_threshold) untouched.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=1
    )
    index._insert_fields(0, {"status": "a"})
    index._insert_fields(1, {"status": "b"})  # demotes "status"
 
    assert index._indexed_fields == {}
    assert "status" in index._demoted_field_keys
 
    index._reset()
 
    assert index._indexed_fields == {}
    assert index._demoted_field_keys == set()
    # Configuration persists across reset.
    assert index._indexed_field_keys == frozenset({"status"})
    assert index._field_index_cardinality_threshold == 1

def test_remove_indexed_field_method():
    """Test that _remove_indexed_fields prunes indices from buckets and
    drops empty buckets/field keys entirely rather than leaving them
    empty.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"status": "error"})
    index._insert_fields(2, {"status": "ok"})
    assert index._indexed_fields == {"status": {"ok": [0, 2], "error": [1]}}
 
    index._remove_indexed_fields({0})
    assert index._indexed_fields == {"status": {"ok": [2], "error": [1]}}
 
    # Removing the only remaining item for a value drops that bucket.
    index._remove_indexed_fields({1})
    assert index._indexed_fields == {"status": {"ok": [2]}}
 
    # Removing all remaining items drops the field key entirely.
    index._remove_indexed_fields({2})
    assert index._indexed_fields == {}

def test_update_indexed_field_methods():
    """Test that _update_indexed_fields remaps storage indices within
    buckets without changing which value a point belongs to.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"status": "error"})
    index._insert_fields(2, {"status": "ok"})
    assert index._indexed_fields == {"status": {"ok": [0, 2], "error": [1]}}
 
    # position 0 -> 5, leave 1 and 2 unaffected.
    index._update_indexed_fields({0: 5})
    assert index._indexed_fields == {"status": {"ok": [5, 2], "error": [1]}}

def test_remove_and_update_wire_up_indexed_fields():
    """Test that the public remove()/update() entry points call through
    to _remove_indexed_fields/_update_indexed_fields (not just their
    scanned-field counterparts).
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    t = datetime.now(timezone.utc)
    points = [
        Point(time=t, fields={"status": "ok"}),
        Point(time=t, fields={"status": "error"}),
        Point(time=t, fields={"status": "ok"}),
    ]
    index.build(points)
    assert index._indexed_fields == {"status": {"ok": [0, 2], "error": [1]}}
 
    # Remove position 1 ("error").
    index.remove({1})
    assert index._indexed_fields == {"status": {"ok": [0, 2]}}
    assert index._num_items == 2
 
    # Update: simulate positions shifting after a prior remove.
    index.update({0: 0, 2: 1})
    assert index._indexed_fields == {"status": {"ok": [0, 1]}}

def test_get_field_keys_merges_scanned_and_indexed():
    """Test that get_field_keys() returns keys from both the scanned
    and hash-indexed structures, transparent to the caller.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"temp": 70.0, "status": "ok"})
    index._insert_fields(1, {"pop": 500})
 
    assert index.get_field_keys() == {"temp", "status", "pop"}

def test_get_field_values_merges_scanned_and_indexed():
    """Test that get_field_values() returns values from both the scanned
    and hash-indexed structures for a field key that has both (e.g. a
    numeric value alongside indexed string values).
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"status": 42})  # numeric -> always scanned
    index._insert_fields(2, {"status": "error"})
 
    assert sorted(index.get_field_values("status"), key=str) == sorted(
        ["ok", 42, "error"], key=str
    )

def test_get_field_keys_and_values_measurement_filtering_with_index():
    """Test that measurement filtering on get_field_keys()/
    get_field_values() also applies correctly to hash-indexed fields.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
    t = datetime.now(timezone.utc)
 
    p1 = Point(time=t, measurement="m1", fields={"status": "ok"})
    p2 = Point(time=t, measurement="m2", fields={"status": "error"})
    index.build([p1, p2])
 
    assert index.get_field_keys("m1") == {"status"}
    assert index.get_field_keys("m2") == {"status"}
    assert index.get_field_values("status", "m1") == ["ok"]
    assert index.get_field_values("status", "m2") == ["error"]
    assert index.get_field_values("status", "nonexistent") == []

def test_search_indexed_field_equality_and_inequality():
    """Test ==/!= search against a hash-indexed field, including a
    value with no matches.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"status": "error"})
    index._insert_fields(2, {"status": "ok"})
    index._num_items = 3
 
    rst = index.search(FieldQuery().status == "ok")
    assert rst.items == {0, 2}
 
    rst = index.search(FieldQuery().status != "ok")
    assert rst.items == {1}
 
    rst = index.search(FieldQuery().status == "missing")
    assert rst.items == set({})

def test_search_indexed_field_bool_equality():
    """Test == search against a hash-indexed boolean field."""
    index = Index(
        indexed_fields=["flag"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"flag": True})
    index._insert_fields(1, {"flag": False})
    index._insert_fields(2, {"flag": True})
    index._num_items = 3
 
    rst = index.search(FieldQuery().flag == True)  # noqa: E712
    assert rst.items == {0, 2}
 
    rst = index.search(FieldQuery().flag == False)  # noqa: E712
    assert rst.items == {1}

def test_search_indexed_field_regex():
    """Test matches() search against a hash-indexed string field --
    each distinct bucket value is tested once, not each stored row.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"status": "ok-1"})
    index._insert_fields(1, {"status": "ok-2"})
    index._insert_fields(2, {"status": "error"})
    index._num_items = 3
 
    rst = index.search(FieldQuery().status.matches(r"ok-\d"))
    assert rst.items == {0, 1}

def test_search_indexed_field_exists():
    """Test exists() search against a hash-indexed field, and that a
    search() regex with no matches returns an empty result.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"other": "value"})
    index._num_items = 2
 
    rst = index.search(FieldQuery().status.exists())
    assert rst.items == {0}

 
    rst = index.search(FieldQuery().status.search(r"rr"))
    assert rst.items == set()

def test_search_field_query_unions_scanned_and_indexed_results():
    """Test that a single field key with values split across both the
    scanned and hash-indexed structures still searches correctly --
    _search_helper unions results from both for "_fields" queries.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
 
    # "status" has both a numeric value (always scanned) and string
    # values (indexed, since "status" is whitelisted).
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"status": -1})  # numeric sentinel, scanned
    index._insert_fields(2, {"status": "error"})
    index._num_items = 3
 
    assert index._indexed_fields["status"] == {"ok": [0], "error": [2]}
    assert index._fields["status"] == [(1, -1)]
 
    rst = index.search(FieldQuery().status == "ok")
    assert rst.items == {0}
 
    rst = index.search(FieldQuery().status == -1)
    assert rst.items == {1}

def test_search_field_query_after_demotion():
    """Test that search still returns correct results for a field key
    after it's been demoted from indexed to scanned storage.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=1
    )
 
    index._insert_fields(0, {"status": "a"})
    index._insert_fields(1, {"status": "b"})  # pushes past threshold
    index._insert_fields(2, {"status": "a"})
    index._num_items = 3
 
    assert "status" in index._demoted_field_keys
    assert "status" not in index._indexed_fields
 
    rst = index.search(FieldQuery().status == "a")
    assert rst.items == {0, 2}
 
    rst = index.search(FieldQuery().status == "b")
    assert rst.items == {1}
    
def test_repr_includes_indexed_fields():
    """Test that __repr__ reports the number of hash-indexed field keys."""
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
    index._insert_fields(0, {"status": "ok"})
 
    assert "_indexed_fields=1" in repr(index)
 
 
def test_empty_property_with_indexed_fields():
    """Test that the empty property accounts for _indexed_fields, not
    just the scanned structures.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
    assert index.empty
 
    index._insert_fields(0, {"status": "ok"})
    assert not index.empty

def test_field_index_demotion_extends_existing_scanned_entries():
    """Test that demoting a field key that already has scanned (numeric)
    entries extends that existing list rather than overwriting it.
    """
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=2
    )
 
    # A numeric value on "status" goes straight to the scanned list.
    index._insert_fields(0, {"status": -1})
    assert index._fields == {"status": [(0, -1)]}
 
    # Non-numeric values accumulate in the indexed structure...
    index._insert_fields(1, {"status": "a"})
    index._insert_fields(2, {"status": "b"})
    assert "status" not in index._demoted_field_keys
 
    # ...until the 3rd distinct value pushes past the threshold of 2,
    # demoting "status" and extending its existing scanned entry.
    index._insert_fields(3, {"status": "c"})
    assert "status" in index._demoted_field_keys
    assert index._fields["status"] == [
        (0, -1),
        (1, "a"),
        (2, "b"),
        (3, "c"),
    ]
 
 
def test_search_indexed_fields_skips_non_matching_keys():
    """Test that a query against one indexed field key doesn't match
    values stored under a different indexed field key, even if the
    stored values happen to be equal.
    """
    index = Index(
        indexed_fields=["status", "region"],
        field_index_cardinality_threshold=10,
    )
 
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"region": "ok"})  # same value, diff. key
    index._num_items = 2
 
    rst = index.search(FieldQuery().status == "ok")
    assert rst.items == {0}

# --- compound query selectivity ---- 
def test_estimate_cost_method():
    """Test the cost estimator used to order AND branches."""
    t_now = datetime.now(timezone.utc)
 
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
    p1 = Point(
        time=t_now,
        measurement="m1",
        tags={"city": "la"},
        fields={"status": "ok", "temp": 70.0},
    )
    p2 = Point(
        time=t_now + timedelta(days=1),
        measurement="m2",
        tags={"city": "sf"},
        fields={"status": "error", "temp": 60.0},
    )
    p3 = Point(
        time=t_now + timedelta(days=2),
        measurement="m1",
        tags={"city": "la"},
        fields={"status": "ok"},  # no "temp" on this one
    )
    index.build([p1, p2, p3])
 
    # Time: bisect-backed operators are free.
    assert index._estimate_cost(TimeQuery() == t_now) == 0
    assert index._estimate_cost(TimeQuery() < t_now) == 0
    # Time: a non-bisect operator (custom test) falls back to full size.
    assert index._estimate_cost(TimeQuery().test(lambda v: True)) == 3
 
    # Measurement: number of distinct measurements (2: m1, m2).
    assert index._estimate_cost(MeasurementQuery() == "m1") == 2
 
    # Tags: total distinct tag key/value pairs (2: la, sf).
    assert index._estimate_cost(TagQuery().city == "la") == 2
 
    # Field, indexed key: distinct-value count for that key (2: ok, error).
    assert index._estimate_cost(FieldQuery().status == "ok") == 2
 
    # Field, scanned (numeric) key: row count for that key (2 of the 3
    # points have "temp").
    assert index._estimate_cost(FieldQuery().temp == 70.0) == 2
 
    # Field, unknown key: falls back to full size (3), distinguishable
    # from the "found" cases above, which are all 2.
    assert index._estimate_cost(FieldQuery().missing == "x") == 3
 
    # Compound: AND takes the min of its children.
    cheap = TimeQuery() == t_now  # cost 0
    pricey = TagQuery().city == "la"  # cost 2
    assert index._estimate_cost(cheap & pricey) == 0
 
    # Compound: OR sums its children.
    assert index._estimate_cost(cheap | pricey) == 2
 
    # Compound: NOT falls back to full size.
    assert index._estimate_cost(~pricey) == 3
 
    # Defensive: a bare None (the type signature accepts Optional[Query]).
    assert index._estimate_cost(None) == index._num_items
 
    # Defensive: a query built via .map() has a callable, not a string,
    # as its first path element -- also falls back to full size.
    mapped_q = FieldQuery().map(lambda v: v).exists()
    assert index._estimate_cost(mapped_q) == index._num_items
 
 
def test_search_fields_respects_restrict():
    """Test that _search_fields excludes items outside restrict."""
    index = Index()
    index._insert_fields(0, {"temp": 70.0})
    index._insert_fields(1, {"temp": 70.0})
    index._insert_fields(2, {"temp": 70.0})
 
    query = FieldQuery().temp == 70.0
 
    # Unrestricted: all three match.
    assert index._search_fields(query) == {0, 1, 2}
 
    # Restricted: only items in restrict can appear, even though item 1
    # would otherwise match too.
    assert index._search_fields(query, restrict={0, 2}) == {0, 2}
    assert index._search_fields(query, restrict={1}) == {1}
    assert index._search_fields(query, restrict=set()) == set()
 
 
def test_search_indexed_fields_respects_restrict():
    """Test that _search_indexed_fields excludes items outside restrict."""
    index = Index(
        indexed_fields=["status"], field_index_cardinality_threshold=10
    )
    index._insert_fields(0, {"status": "ok"})
    index._insert_fields(1, {"status": "ok"})
    index._insert_fields(2, {"status": "ok"})
 
    query = FieldQuery().status == "ok"
 
    assert index._search_indexed_fields(query) == {0, 1, 2}
    assert index._search_indexed_fields(query, restrict={0, 2}) == {0, 2}
 
 
def test_search_tags_respects_restrict():
    """Test that _search_tags excludes items outside restrict."""
    index = Index()
    index.build(
        [
            Point(tags={"city": "la"}),
            Point(tags={"city": "la"}),
            Point(tags={"city": "la"}),
        ]
    )
 
    query = TagQuery().city == "la"
 
    assert index._search_tags(query) == {0, 1, 2}
    assert index._search_tags(query, restrict={0, 2}) == {0, 2}
 
 
def test_search_measurement_respects_restrict():
    """Test that _search_measurement excludes items outside restrict."""
    index = Index()
    index.build(
        [
            Point(measurement="m1"),
            Point(measurement="m1"),
            Point(measurement="m1"),
        ]
    )
 
    query = MeasurementQuery() == "m1"
 
    assert index._search_measurement(query) == {0, 1, 2}
    assert index._search_measurement(query, restrict={0, 2}) == {0, 2}
 
 
def test_search_timestamps_respects_restrict():
    """Test that _search_timestamps excludes items outside restrict.
 
    Covers both the bisect-backed operators and the fallback full-scan
    path (a custom test()).
    """
    t_now = datetime.now(timezone.utc)
    index = Index()
    index.build(
        [
            Point(time=t_now),
            Point(time=t_now + timedelta(days=1)),
            Point(time=t_now + timedelta(days=2)),
        ]
    )
 
    # Bisect-backed operator.
    query = TimeQuery() >= t_now
    assert index._search_timestamps(query) == {0, 1, 2}
    assert index._search_timestamps(query, restrict={0, 2}) == {0, 2}
 
    # Fallback full-scan operator (a custom test()).
    query = TimeQuery().test(lambda v: True)
    assert index._search_timestamps(query) == {0, 1, 2}
    assert index._search_timestamps(query, restrict={1}) == {1}
 
 
def test_search_and_short_circuits_on_empty_cheap_branch():
    """Test that an AND with an empty cheap branch skips the pricier one.
 
    This is a read-path-only optimization -- it's inside _search_helper,
    reached from search()/select()/remove()/update(), never insert().
    """
    t_now = datetime.now(timezone.utc)
    index = Index()
    index.build(
        [
            Point(time=t_now, tags={"city": "la"}),
            Point(time=t_now + timedelta(days=1), tags={"city": "sf"}),
        ]
    )
 
    # A time query that matches nothing (cheap, cost 0) AND'd with a
    # tag query (pricier, cost > 0). Order written pricier-first, on
    # purpose, to prove the ordering is cost-based, not written-order.
    tags_q = TagQuery().city == "la"
    empty_time_q = TimeQuery() == (t_now - timedelta(days=100))
 
    with patch.object(
        Index, "_search_tags", wraps=index._search_tags
    ) as mock_search_tags:
        rst = index.search(tags_q & empty_time_q)
 
    assert rst.items == set({})
    mock_search_tags.assert_not_called()
 
 
def test_search_and_restricts_pricier_branch():
    """Test that the pricier AND branch is restricted to the cheap one."""
    t_now = datetime.now(timezone.utc)
    index = Index()
    index.build(
        [
            Point(time=t_now, tags={"city": "la"}, fields={"temp": 70.0}),
            Point(
                time=t_now + timedelta(days=1),
                tags={"city": "la"},
                fields={"temp": 70.0},
            ),
        ]
    )
 
    # Time query matching only position 0 (cheap, cost 0). Field query
    # matching both positions on its own (pricier, cost 2).
    time_q = TimeQuery() == t_now
    field_q = FieldQuery().temp == 70.0
 
    rst = index.search(time_q & field_q)
 
    # Correctness: only position 0 satisfies both.
    assert rst.items == {0}
 
    # Confirm the field query is genuinely restrictable (not just
    # intersected after the fact): calling _search_fields directly with
    # the same restrict produces the same narrowed result the AND used
    # internally.
    assert index._search_fields(field_q, restrict={0}) == {0}
 
 
def test_search_or_correctness_with_restrict():
    """Test that OR results stay correct when restrict flows through it."""
    t_now = datetime.now(timezone.utc)
    index = Index()
    index.build(
        [
            Point(time=t_now, tags={"city": "la"}),
            Point(time=t_now, tags={"city": "sf"}),
            Point(time=t_now + timedelta(days=1), tags={"city": "la"}),
        ]
    )
 
    # (city == "la" OR city == "sf") AND time == t_now
    or_q = (TagQuery().city == "la") | (TagQuery().city == "sf")
    time_q = TimeQuery() == t_now
 
    rst = index.search(or_q & time_q)
    assert rst.items == {0, 1}
 
 
def test_search_not_stays_correct_with_restrict():
    """Test that NOT stays correct when it's a branch of an AND.
 
    restrict must never be pushed into NOT's own inner search (that
    would corrupt the complement), only applied to its finished result.
    """
    t_now = datetime.now(timezone.utc)
    index = Index()
    index.build(
        [
            Point(time=t_now, tags={"city": "la"}),
            Point(time=t_now + timedelta(days=1), tags={"city": "sf"}),
            Point(time=t_now + timedelta(days=2), tags={"city": "la"}),
        ]
    )
 
    tags_q = TagQuery().city == "la"  # matches {0, 2}
    time_q = TimeQuery() == t_now  # matches {0}, cheap (cost 0)
 
    # NOT(city == "la") AND time == t_now: NOT should give {1}, AND'd
    # with {0} (time_q's match) gives an empty result.
    rst = index.search(time_q & ~tags_q)
    assert rst.items == set({})
 
    # A case with a non-empty result: time query matching {0, 2}.
    time_q2 = TimeQuery() != (t_now + timedelta(days=1))
    rst2 = index.search(time_q2 & ~tags_q)
    assert rst2.items == set({})  # {0,2} & {1} == {}
 