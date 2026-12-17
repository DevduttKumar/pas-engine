"""Shared PostgreSQL connection helper.

Single source of truth for opening DB connections, replacing the previously
duplicated get_db_connection() copies in main.py, auth.py and ivr_routes.py.
"""
import psycopg2
from psycopg2.extras import RealDictCursor

from .config import DB_CONFIG


def get_db_connection(dict_cursor: bool = True):
    """Open a new PostgreSQL connection.

    By default rows are returned as dicts (RealDictCursor), which is what most
    callers expect. Pass dict_cursor=False for positional tuple rows (auth.py
    indexes its result rows by position).
    """
    if dict_cursor:
        return psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
    return psycopg2.connect(**DB_CONFIG)
