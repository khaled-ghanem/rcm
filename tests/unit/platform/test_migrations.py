import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text

from rcm.db.session import make_engine


def test_existing_product_schema_can_add_platform_tables_without_losing_old_keys(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    with engine.begin() as db:
        db.execute(text("CREATE TABLE api_keys (id INTEGER PRIMARY KEY, name VARCHAR(100))"))
        db.execute(text("CREATE TABLE scored_lines (id INTEGER PRIMARY KEY, tenant_id VARCHAR(64))"))
        db.execute(text("INSERT INTO scored_lines(id, tenant_id) VALUES (1, 'old-hospital')"))
        db.execute(text("INSERT INTO api_keys(id, name) VALUES (1, 'old integration')"))
        path = Path(__file__).resolve().parents[3] / "alembic/versions/0031_product_platform.py"
        spec = importlib.util.spec_from_file_location("platform_migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with Operations.context(MigrationContext.configure(db)):
            module.upgrade()
            module.upgrade()  # Additive bootstrapping must tolerate an already-upgraded schema.
        assert db.scalar(text("SELECT name FROM api_keys WHERE id=1")) == "old integration"
        columns = {c["name"] for c in inspect(db).get_columns("api_keys")}
        assert {"services", "expires_at", "provider_id"} <= columns
        assert db.scalar(text("SELECT tenant_id FROM scored_lines WHERE id=1")) == "old-hospital"
        assert db.scalar(text("SELECT member_key FROM scored_lines WHERE id=1")) is None
        assert "ix_scored_lines_tenant_member" in {i["name"] for i in inspect(db).get_indexes("scored_lines")}
        tables = set(inspect(db).get_table_names())
        assert {"product_activations", "privacy_requests", "workspace_owners", "api_usage_subjects"} <= tables
        assert not any(name.startswith("control_") for name in tables)
    engine.dispose()


def test_usage_buckets_gain_the_overage_column_and_keep_their_rows(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'overage.db'}")
    with engine.begin() as db:
        db.execute(text("CREATE TABLE api_usage_buckets (tenant_id VARCHAR(64), service VARCHAR(24), period VARCHAR(7), "
                        "used INTEGER, reserved INTEGER, completed_requests INTEGER)"))
        db.execute(text("INSERT INTO api_usage_buckets VALUES ('old-hospital', 'claims', '2026-10', 7, 0, 3)"))
        path = Path(__file__).resolve().parents[3] / "alembic/versions/0032_usage_overage.py"
        spec = importlib.util.spec_from_file_location("overage_migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with Operations.context(MigrationContext.configure(db)):
            module.upgrade()
            module.upgrade()  # tolerates an already-upgraded schema
        assert db.execute(text("SELECT used, overage FROM api_usage_buckets")).one() == (7, 0)
    engine.dispose()
