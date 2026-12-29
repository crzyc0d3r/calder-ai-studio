"""PostgreSQL workspaces isolated from the suite and from concurrent tests."""

from contextlib import contextmanager
import os
from unittest.mock import patch
from uuid import uuid4

from . import storage


@contextmanager
def workspace():
    """Yield a private schema name. The first connection applies normal migrations."""
    database = "test_" + uuid4().hex
    try:
        yield database
    finally:
        storage.drop_test_schema(database)


@contextmanager
def server_workspace():
    """Keep loopback tests out of the developer's account and workspace schemas."""
    with workspace() as database, patch.dict(os.environ, CALDER_WORKSPACE=database):
        for setting in ("CALDER_ACCOUNTS", "CALDER_PROXY_ORIGIN", "CALDER_PROXY_TOKEN"):
            os.environ.pop(setting, None)
        yield database
