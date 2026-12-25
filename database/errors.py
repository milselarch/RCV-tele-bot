"""
The exception types the data layer raises.

Every "row not found" path in `database/api/*` raises `DoesNotExist`; the
bridge's `rcv_db_py.NotFound` is translated into it, so call sites never have
to know whether a miss came from a lookup or a write.
"""

from __future__ import annotations


class DoesNotExist(Exception):
    """
    The requested row does not exist.
    """


class MultipleObjectsReturned(Exception):
    """
    A query that expects at most one row matched several.
    """
