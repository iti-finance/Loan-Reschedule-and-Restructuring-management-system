import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_deleted_loan_number_can_be_reused_without_changing_history():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0025_fresh_loan_after_delete.py"
    spec = importlib.util.spec_from_file_location("fresh_loan_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE loan_accounts (id INTEGER PRIMARY KEY, loan_account_number VARCHAR(40), "
                             "is_deleted BOOLEAN NOT NULL)")
        conn.exec_driver_sql("CREATE UNIQUE INDEX ix_loan_accounts_loan_account_number "
                             "ON loan_accounts (loan_account_number)")
        conn.exec_driver_sql("INSERT INTO loan_accounts VALUES (1, 'LOAN1', 1)")
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            conn.exec_driver_sql("INSERT INTO loan_accounts VALUES (2, 'LOAN1', 0)")
            rows = conn.exec_driver_sql("SELECT id, is_deleted FROM loan_accounts "
                                        "WHERE loan_account_number = 'LOAN1' ORDER BY id").all()
            assert rows == [(1, 1), (2, 0)]
            with pytest.raises(sa.exc.IntegrityError):
                with conn.begin_nested():
                    conn.exec_driver_sql("INSERT INTO loan_accounts VALUES (3, 'LOAN1', 0)")
            with pytest.raises(RuntimeError, match="deleted and active"):
                migration.downgrade()
