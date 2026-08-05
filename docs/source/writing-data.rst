Writing Data
============

The standard method for inserting a new data point is through the ``db.insert(...)`` method.  To insert more than one Point at the same time, use the ``db.insert_multiple([...])`` method, which accepts an iterable of points (including generators and iterators).  This method processes points in configurable batches for optimal performance and memory usage.

.. hint::

    To save space in text-based storage instances (including ``CSVStorage``), set the ``compact_key_prefixes`` argument to ``true`` in the ``.insert()`` and ``.insert_multiple()`` methods.  This will result in the tag and field keys having a shorter ``t_`` and ``f_`` prefix in front of them in the storage layer rather than the default ``__tag__`` and ``__field__`` prefixes.  Regardless of your choice, TinyFlux will handle Points with either prefix in the database.

.. note:: 

    **Performance Considerations**
    
    Starting in v1.1.0, ``db.insert_multiple([...])`` offers significant performance advantages over multiple ``db.insert(...)`` calls when inserting large datasets. The method processes points in batches (default: 1,000 points per batch), reducing the number of fsync operations and improving throughput.
    
    For real-time data capture where points arrive individually, continue using ``db.insert(...)`` for immediate persistence. For bulk data loading from CSVs, APIs, or other batch sources, use ``db.insert_multiple([...])`` for optimal performance.

.. tip::

    **Tuning Batch Size for Performance**
    
    The ``batch_size`` parameter controls how many points are processed together before writing to storage:
    
    - **Larger batch sizes** = Fewer fsync operations = Better performance, but higher memory usage
    - **Smaller batch sizes** = More frequent writes = Lower memory usage, but potentially slower
    - **Default (1,000)** provides a good balance for most use cases
    
    Examples:
    
    - For memory-constrained environments: ``db.insert_multiple(points, batch_size=100)``
    - For maximum performance with large datasets: ``db.insert_multiple(points, batch_size=10000)``
    - For generators/iterators: The method automatically handles memory efficiently regardless of total size

Example:

>>> from tinyflux import Point
>>> p = Point(
...     measurement="air quality",
...     time=datetime.fromisoformat("2020-08-28T00:00:00-07:00"),
...     tags={"city": "LA"},
...     fields={"aqi": 112}
... )
>>> db.insert(p)

Handling Duplicates
--------------------

By default, ``insert(...)`` and ``insert_multiple([...])`` always append, even if a Point with the same time, measurement, and tags already exists. If you're capturing data from something that might retry or rerun (a sensor, a batch job), you can pass ``on_duplicate`` to control what happens instead:

- ``"skip"`` - leave the existing Point alone, don't insert the new one.
- ``"overwrite"`` - replace the existing Point's field values with the new ones.
- ``"raise"`` - raise a ``ValueError`` instead of inserting.

Two Points are considered duplicates when their **time**, **measurement**, and **complete tag set** match exactly - field values don't factor into it, since that's what ``"overwrite"`` is for.

>>> db.insert(p, on_duplicate="skip")       # ignored if a duplicate exists
>>> db.insert(p, on_duplicate="overwrite")  # replaces the existing point
>>> db.insert(p, on_duplicate="raise")      # errors out on a duplicate

This also works with ``insert_multiple([...])``, where it applies to duplicates within the batch itself as well as against what's already stored - ``"skip"`` keeps the first of a repeated identity, ``"overwrite"`` keeps the last.

.. note::

    Passing ``on_duplicate`` means TinyFlux has to check the incoming Points against what's already stored, so it isn't free - it reads existing data once and buffers the input you're inserting. If you don't need dedup, leave it out and inserts stay as fast and streaming as before.

To recap, these are the two methods supporting the insertion of data.

+------------------------------------------------------------------------------------------------+----------------------------------------------------+
| **Methods**                                                                                    | **Description**                                    |
+================================================================================================+====================================================+
| ``db.insert(point, compact_key_prefixes=False, on_duplicate=None)``                            | Insert one Point into the database.                |
+------------------------------------------------------------------------------------------------+----------------------------------------------------+
| ``db.insert_multiple(points, compact_key_prefixes=False, batch_size=1000, on_duplicate=None)`` | Insert multiple Points with configurable batching. |
+------------------------------------------------------------------------------------------------+----------------------------------------------------+