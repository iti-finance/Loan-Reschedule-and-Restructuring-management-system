import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


@pytest.mark.parametrize("fresh_install", [False, True])
def test_nach_migration_preserves_values_and_bulk_filters(fresh_install):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0023_loan_nach_flag.py"
    spec = importlib.util.spec_from_file_location("nach_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE loan_accounts (ptc_flag VARCHAR(10))")
        if fresh_install:
            conn.exec_driver_sql("ALTER TABLE loan_accounts ADD COLUMN nach_flag VARCHAR(10)")
        conn.exec_driver_sql("INSERT INTO loan_accounts (ptc_flag) VALUES ('Y'), ('N'), (NULL)")
        criteria = {"ptc_flags": ["N"], "states": ["Maharashtra"]}
        tables = []
        for name in ("simulation_batches", "simulation_criteria_presets"):
            table = sa.Table(name, sa.MetaData(), sa.Column("id", sa.Integer, primary_key=True),
                             sa.Column("criteria", sa.JSON))
            table.create(conn)
            conn.execute(table.insert().values(id=1, criteria=criteria))
            tables.append(table)
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert conn.exec_driver_sql("SELECT nach_flag FROM loan_accounts").scalars().all() == ["Y", "N", None]
            for table in tables:
                assert conn.scalar(sa.select(table.c.criteria)) == {"nach_flags": ["N"], "states": ["Maharashtra"]}
            migration.downgrade()
            assert conn.exec_driver_sql("SELECT ptc_flag FROM loan_accounts").scalars().all() == ["Y", "N", None]
            for table in tables:
                assert conn.scalar(sa.select(table.c.criteria)) == criteria
