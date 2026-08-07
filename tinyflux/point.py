"""Definition of the TinyFlux Point class.

A Point is the data type upon which TinyFlux manages.  It contains the time
data and metadata for an individual observation.  Points are serialized and
deserialized from Storage. SimpleQuery act upon individual Points.

A Point is comprised of a timestamp, a measurement, fields, and tags.

Fields contain string keys and numeric, string, or boolean values (or
None), while tags contain string/string key-values.  This is enforced
upon Point instantiation. Range-based field queries (<, <=, >, >=) are
still numeric-only -- see tinyflux.queries -- but equality-style
comparisons (==, !=, exists(), matches(), search()) also accept string
and boolean field values.

Usage:

>>> from tinyflux import Point
>>> p = Point(
        time=datetime.now(timezone.utc),
        measurement="my measurement",
        fields={"my field": 123.45},
        tags={"my tag key": "my tag value"}
    )

"""

from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional, Sequence, Union

TagSet = Dict[str, Optional[str]]
FieldValue = Union[int, float, str, bool, None]
FieldSet = Dict[str, FieldValue]


def validate_tags(tags: Any) -> None:
    """Validate tags.

    Args:
        tags: The object to validate.

    Raises:
        ValueError: Exception if tags cannot be validated.
    """
    if not isinstance(tags, Mapping):
        raise ValueError("Tag set must be a mapping.")

    # Check keys.
    if not all(isinstance(i, str) for i in tags.keys()):
        raise ValueError("Tag set must contain only string keys.")

    # Check values.
    if not all(i is None or isinstance(i, str) for i in tags.values()):
        raise ValueError("Tag set must contain only string values or None.")

    return


def validate_fields(fields: Any) -> None:
    """Validate fields.

    Args:
        fields: The object to validate.

    Raises:
        ValueError: Exception if fields cannot be validated.
    """
    if not isinstance(fields, Mapping):
        raise ValueError("Field set must be a mapping.")

    # Check keys.
    if not all(isinstance(i, str) for i in fields):
        raise ValueError("Field set must contain only string keys.")

    # Check values. bool is checked before (int, float) since bool is a
    # subclass of int and could be misclassified.
    for i in fields.values():
        if i is None:
            continue

        if isinstance(i, bool):
            continue

        if isinstance(i, str):
            continue

        if isinstance(i, (int, float)):
            continue

        raise ValueError(
            "Field set must contain only numeric, string, or boolean "
            "values, or None."
        )

    return


class Point:
    """Define the Point class.

    This is the only data type that TinyFlux handles directly.  It is composed
    of a timestamp, measurement, tag-set, and field-set.

    Usage:
        >>> p = Point(
                time=datetime.now(timezone.utc),
                measurement="my measurement",
                fields={"my field": 123.45},
                tags={"my tag key": "my tag value"}
            )
    """

    # Sigils used to serialize field values to/from their on-disk string
    # form (see _serialize_field_value/_deserialize_field_value). None of
    # these can collide with a serialized numeric value (str(float(...)))
    # or a legacy row written before string/bool field support existed,
    # so old on-disk data still deserializes as before.
    _none_str = "_none"
    _bool_true_str = "_bool_True"
    _bool_false_str = "_bool_False"
    _str_value_prefix = "_str_"
    default_measurement_name = "_default"
    _valid_kwargs = set(["time", "measurement", "tags", "fields"])
    __slots__ = ("_time", "_measurement", "_tags", "_fields")

    _default_tag_key_prefix = "_tag_"
    _default_field_key_prefix = "_field_"
    _compact_tag_key_prefix = "t_"
    _compact_field_key_prefix = "f_"

    _time: Optional[datetime]
    _measurement: str
    _tags: TagSet
    _fields: FieldSet

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Init a Point.

        Attributes:
            time: Timestamp. Defaults to time at instantiation.
            measurement: Measurement. Defaults to "_default".
            tags: Tag set. Defaults to empty set.
            fields: Field set. Defaults to empty set.
        """
        # Test for args.
        if args:
            raise TypeError(
                "Point may contain keyword args for time, "
                "measurement, tags, and fields only."
            )

        if kwargs:
            self._validate_kwargs(kwargs)

            self._time = kwargs.get("time", datetime.now(timezone.utc))
            self._measurement = kwargs.get(
                "measurement", self.default_measurement_name
            )
            self._tags = kwargs.get("tags", {})
            self._fields = kwargs.get("fields", {})
        else:
            self._time = None
            self._measurement = self.default_measurement_name
            self._tags = {}
            self._fields = {}

    @property
    def time(self) -> Optional[datetime]:
        """Get time."""
        return self._time

    @time.setter
    def time(self, value: Any) -> None:
        """Set time."""
        if not isinstance(value, datetime):
            raise ValueError("Time must be datetime object.")
        self._time = value

    @property
    def measurement(self) -> str:
        """Get measurement."""
        return self._measurement

    @measurement.setter
    def measurement(self, value: Any) -> None:
        """Set measurement."""
        if not isinstance(value, str):
            raise ValueError("Measurement must be a string.")
        self._measurement = value

    @property
    def tags(self) -> TagSet:
        """Get tags."""
        return self._tags

    @tags.setter
    def tags(self, value: Any) -> None:
        """Set tags."""
        validate_tags(value)
        self._tags = value

    @property
    def fields(self) -> FieldSet:
        """Get fields."""
        return self._fields

    @fields.setter
    def fields(self, value: Any) -> None:
        """Get fields."""
        validate_fields(value)
        self._fields = value

    def __eq__(self, other: Any) -> bool:
        """Define __eq__.

        Args:
            other: Another Point instance.

        Returns:
            All point attributes are equivalent.
        """
        if isinstance(other, self.__class__):
            return (
                self._time == other._time
                and self._measurement == other._measurement
                and self._tags == other._tags
                and self._fields == other._fields
            )

        return False

    def __repr__(self) -> str:
        """Return printable representation of Point."""
        repr_str = "Point("

        # Add time.
        repr_str += f"time={self._time.isoformat() if self._time else 'None'}, "

        # Add measurement.
        repr_str += f"measurement={self._measurement}"

        # Add tags.
        if self._tags:
            tags_str = "; ".join(f"{k}:{str(v)}" for k, v in self._tags.items())
            repr_str += f", tags={tags_str}"

        # Add fields.
        if self._fields:
            tags_str = "; ".join(
                f"{k}:{str(v)}" for k, v in self._fields.items()
            )
            repr_str += f", fields={tags_str}"

        # Add the end.
        repr_str += ")"

        return repr_str

    def _deserialize_from_list(self, row: Sequence[str]) -> "Point":
        """Deserialize a python list of utf-8 strings to a Point.

        Args:
            row: A well-formed row of strings, representing a Point.

        Returns:
            A Point object.
        """
        p_time = datetime.fromisoformat(row[0]).replace(tzinfo=timezone.utc)
        p_measurement = row[1]

        p_tags: TagSet = {}
        p_fields: FieldSet = {}

        row_len = len(row)
        i = 2

        # Check for tag key/values.
        while i < row_len:
            # Default tag key prefix is "_tag_" (most-used case).
            if row[i][1] == "t":
                t_key = row[i][len(self._default_tag_key_prefix) :]
            # Compact tag key prefix is "t_".
            elif row[i][0] == "t":
                t_key = row[i][len(self._compact_tag_key_prefix) :]
            # Otherwise, its a field -> continue.
            else:
                break

            t_value = None if row[i + 1] == self._none_str else str(row[i + 1])
            p_tags[t_key] = t_value
            i += 2

        # Check for field key/values.
        while i < row_len:
            # Default field key prefix is "_field_" (most-used case).
            if row[i][1] == "f":
                f_key = row[i][len(self._default_field_key_prefix) :]
            # Compact field key prefix is "f_".
            else:
                f_key = row[i][len(self._compact_field_key_prefix) :]

            p_fields[f_key] = self._deserialize_field_value(row[i + 1])
            i += 2

        self._time = p_time
        self._measurement = p_measurement
        self._tags = p_tags
        self._fields = p_fields

        return self

    def _serialize_to_list(
        self, compact_key_prefixes: bool = False
    ) -> Sequence[str]:
        """Serialize a Point to a tuple of strings.

        Args:
            compact_key_prefixes: Use compact key prefixes.

        Returns:
            A well-formed tuple of strings, representing a Point.

        Usage:
            >>> sp = Point()._serialize_to_list()
        """
        # Time.
        t = (
            self._time.replace(tzinfo=None).isoformat()
            if self._time
            else self._none_str
        )

        # Measurement.
        m = str(self._measurement or self._none_str)

        # Tags.
        tag_key_prefix = (
            self._compact_tag_key_prefix
            if compact_key_prefixes
            else self._default_tag_key_prefix
        )
        tags = (
            (
                f"{tag_key_prefix}{k}",
                self._none_str if v is None else str(v),
            )
            for k, v in self._tags.items()
        )

        # Fields.
        field_key_prefix = (
            self._compact_field_key_prefix
            if compact_key_prefixes
            else self._default_field_key_prefix
        )
        fields = (
            (f"{field_key_prefix}{k}", self._serialize_field_value(v))
            for k, v in self._fields.items()
        )

        # Flatten.
        row = (
            t,
            m,
            *(i for p in tags for i in p),
            *(i for p in fields for i in p),
        )

        return row

    def _serialize_field_value(self, v: FieldValue) -> str:
        """Serialize a single field value to its on-disk string form.

        Order matters: bool before str before the numeric fallback, same
        reasoning as validate_fields (bool is a subclass of int).

        Args:
            v: A field value (numeric, str, bool, or None).

        Returns:
            The value's on-disk string representation.
        """
        if v is None:
            return self._none_str

        if isinstance(v, bool):
            return self._bool_true_str if v else self._bool_false_str

        if isinstance(v, str):
            return f"{self._str_value_prefix}{v}"

        return str(float(v))

    def _deserialize_field_value(self, raw: str) -> FieldValue:
        """Deserialize a single on-disk field value string.

        Sigil checks happen before the legacy int/float parse attempts.
        Old files never contain these sigils, so legacy rows fall through
        unchanged.

        Args:
            raw: The on-disk string representation of a field value.

        Returns:
            The deserialized field value (numeric, str, bool, or None).
        """
        if raw == self._bool_true_str:
            return True

        if raw == self._bool_false_str:
            return False

        if raw.startswith(self._str_value_prefix):
            return raw[len(self._str_value_prefix) :]

        if raw.isdigit() or (raw[0] == "-" and raw[1:].isdigit()):
            return int(raw)

        try:
            return float(raw)
        except Exception:
            return None

    def _validate_kwargs(self, kwargs: Any) -> None:
        """Validate args and kwargs.

        Helper function validates types of 'time' and 'measurement' arguments.

        Args:
            args: Reference to Point constructor args.
            kwargs: Reference to Point constructor kwargs.

        Raises:
            TypeError: Bad argument keyword.
            ValueError: Unexpected type encountered.
        """
        # Test for bad kwargs.
        unexpected_kwargs = set(kwargs.keys()) - self._valid_kwargs

        if unexpected_kwargs:
            raise TypeError(
                f"Unexpected kwargs "
                f"{', '.join(sorted(list(unexpected_kwargs)))}"
            )

        # Check time.
        if "time" in kwargs and not isinstance(kwargs["time"], datetime):
            raise ValueError("Time must be datetime object.")

        # Check measurement.
        if "measurement" in kwargs and not isinstance(
            kwargs["measurement"], str
        ):
            raise ValueError("Measurement must be a string.")

        # check
        if "tags" in kwargs:
            validate_tags(kwargs["tags"])

        # Check fields.
        if "fields" in kwargs:
            validate_fields(kwargs["fields"])

        return
