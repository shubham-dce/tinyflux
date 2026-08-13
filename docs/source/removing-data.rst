Removing Points
===============

TinyFlux supports the removal of points with two methods.  To remove by query, the ``remove()`` method is provided, and to remove all, use the ``remove_all()`` method.  See below for examples.

.. note:: 

    If you are a developer, or are otherwise interested in how TinyFlux performs deletes behind the scenes, see the :doc:`design-principles` page.

The following will remove all points with the measurement value of "US Metros":

>>> Measurement = MeasurementQuery()
>>> db.remove(Measurement == "US Metros")

The following is an example of a manual time-based eviction.

>>> from datetime import datetime, timedelta, timezone
>>> Time = TimeQuery()
>>> t = datetime.now(timezone.utc) - timedelta(days=7)
>>> # Remove all points older that seven days.
>>> db.remove(Time < t)

To remove everything in the database , invoke ``remove_all()``:

>>> db.remove_all()

.. warning:: 

    Like all other operations in TinyFlux, you cannot roll back the actions of ``remove()`` or ``remove_all()``.  There is no confirmation step, no access-control mechanism that prevents non-admins from performing this action, nor are there automatic snapshots stored anywhere.  If you need these kinds of features, TinyFlux is not for you.


To recap, these are the two methods supporting the removal of data.

+------------------------+-----------------------------------------------+
| **Methods**                                                            |
+------------------------+-----------------------------------------------+
| ``db.remove(query)``   | Remove any point matching the input query.    |
+------------------------+-----------------------------------------------+
| ``db.remove_all()``    | Remove all points.                            |
+------------------------+-----------------------------------------------+

Retention Policy
=================

If you're running TinyFlux for a long-lived application, you may only care about the last N days/weeks/months of data, and would rather not write and schedule your own cleanup job around ``remove()``. TinyFlux can do this for you with an optional retention policy.

This is off by default -- data is kept forever, exactly like before -- so nothing changes unless you opt in.

To turn it on, pass ``retention`` to the constructor, either as a ``timedelta`` or a number of seconds:

>>> from datetime import timedelta
>>> db = TinyFlux("db.csv", retention=timedelta(days=30))

Points older than 30 days become eligible for automatic removal. This is a database-wide policy -- it isn't scoped to a particular measurement.

You can change or disable the policy at any time with ``set_retention()``. Any points that are already past the new retention period are removed right away:

>>> db.set_retention(timedelta(days=7))
3
>>> db.set_retention(None)  # Turn retention off again.
0

.. note::

    Retention checks run on insert and update operations. When the index is valid, checking the oldest timestamp is O(1). Without a valid index,
    full scans are limited by ``retention_check_interval`` (100 by default).

    Use ``db.enforce_retention()`` to run a check immediately.

The current policy is available via the ``retention`` property, or ``None`` if it's off:

>>> db.retention
datetime.timedelta(days=7)

+---------------------------------+-------------------------------------------------------------------+
| **Methods**                                                                                         |
+---------------------------------+-------------------------------------------------------------------+
| ``db.retention``                | The current retention policy as a ``timedelta``, or ``None``.     |
+---------------------------------+-------------------------------------------------------------------+
| ``db.set_retention(retention)`` | Set, change, or disable the retention policy. Purges anything     |
|                                 | already past the new policy immediately.                          |
+---------------------------------+-------------------------------------------------------------------+
| ``db.enforce_retention()``      | Force a retention check now, bypassing the throttle.              |
+---------------------------------+-------------------------------------------------------------------+


Removing Tags and Fields
========================

TinyFlux supports the removal of individual tag and field key/values through the `unset_tags` and `unset_fields` arguments to `.update()` and `.update_all()`.  The values can be either individual strings, or lists of strings.  See below for examples.

The following will remove all tags with the key of "city" from the database:

>>> db.update_all(unset_tags="city")

The following will remove all tags with the keys of "state" and "country" from the database:

>>> db.update_all(unset_tags=["state", "country"])

The following will remove all tags with the key of "temperature" from all Points in the "bedroom" measurement:

>>> db.update(MeasurementQuery() == "bedroom", unset_tags=["temperature"])

.. warning:: 

    Like all other operations in TinyFlux, you cannot roll back the actions of ``update()`` or ``update_all()``.  There is no confirmation step, no access-control mechanism that prevents non-admins from performing this action, nor are there automatic snapshots stored anywhere.  If you need these kinds of features, TinyFlux is not for you.


To recap, these are the two methods supporting the removal of individual tags and fields from points.

+------------------------------------------------------------+------------------------------------------------------------+
| **Methods**                                                                                                             |
+------------------------------------------------------------+------------------------------------------------------------+
| ``db.update(query, unset_tags=..., unset_fields=...)``     | Remove the tags and fields from points matching the query. |
+------------------------------------------------------------+------------------------------------------------------------+
| ``db.update_all(query, unset_tags=..., unset_fields=...)`` | Remove specified tags and fields from all points.          |
+------------------------------------------------------------+------------------------------------------------------------+