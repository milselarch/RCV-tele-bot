"""
Small shared types for the data layer.
"""

from __future__ import annotations


class UserID(int):
    """
    A `users.id` value (not the telegram id).

    Kept as a distinct type so a telegram id can never be passed where a
    database row id is expected — the mistake is easy to make because both are
    `int`s and both come from the same telegram update.
    """
