"""
Log in to WRDS once, and never a second time in the same run.

Every login attempt sends a two-factor (Duo) request, and a few in a row can lock
the account. `wrds.Connection` tries again by itself when a login fails, and
SQLAlchemy logs in again when a connection is lost. Here both raise an error
instead. If the login fails, find out why before running the pull again.
"""

from contextlib import contextmanager

import psycopg2
import sqlalchemy as sa
import wrds
from wrds import sql as wrds_sql


def _login_once(username):
    """A function that opens the connection on its first call and fails on any later one."""
    attempts = []

    def login():
        if attempts:
            raise RuntimeError(
                "The WRDS login failed or the connection was lost. Not logging in again, "
                "because each attempt sends a Duo request."
            )
        attempts.append(1)
        print("Logging in to WRDS once. Approve the Duo request.", flush=True)
        # The password comes from ~/.pgpass. No connect_timeout: after a timeout,
        # libpq may try another address of the same host. No Kerberos: it would
        # be one more attempt.
        return psycopg2.connect(
            host=wrds_sql.WRDS_POSTGRES_HOST,
            port=wrds_sql.WRDS_POSTGRES_PORT,
            dbname=wrds_sql.WRDS_POSTGRES_DB,
            user=username,
            gssencmode="disable",
            keepalives_idle=30,
            **wrds_sql.WRDS_CONNECT_ARGS,
        )

    return login


@contextmanager
def wrds_session(username):
    """One WRDS connection for the whole pull, as a `wrds.Connection`."""
    if not username:
        raise ValueError("Set WRDS_USERNAME in .env")
    db = wrds.Connection(autoconnect=False, wrds_username=username)
    db.engine = sa.create_engine(
        "postgresql://",
        creator=_login_once(username),
        isolation_level="AUTOCOMMIT",
        poolclass=sa.pool.StaticPool,
    )
    db.connection = db.engine.connect()
    try:
        db.load_library_list()
        yield db
    finally:
        db.close()
