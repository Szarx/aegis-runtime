import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from aegis_collector.api import create_app
from aegis_collector.ingestion.otlp import decode
from aegis_collector.storage import PostgresSpanStore, StorageError
from aegis_collector.storage.approvals import ApprovalConflict
from aegis_collector.storage.backup import ARCHIVE_NAME, check_backup, create_backup, restore_backup
from aegis_collector.storage.maintenance import MaintenanceError, apply_retention, inspect_storage, preview_retention, retention_history
from tests.fixtures.migrations import remove_maintenance
from tests.fixtures.otlp import request_for
from tests.fixtures.reviewed import payload

DATABASE = os.environ.get("AEGIS_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]
BEFORE = date(2001, 1, 1)
QUERY = {"Authorization": "Bearer synthetic-query"}
REVIEW = {"Authorization": "Bearer synthetic-review"}
EXECUTION = {"Authorization": "Bearer synthetic-execution"}


@unittest.skipUnless(DATABASE, "dedicated PostgreSQL required")
class MaintenancePostgres(unittest.TestCase):
    def setUp(self):
        self.schema = "test_maintenance_" + uuid4().hex
        self.store = PostgresSpanStore(DATABASE, self.schema)
        self.addCleanup(self.drop_schema)

    def drop_schema(self):
        with psycopg.connect(DATABASE) as connection:
            connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(self.schema)))

    def seed(self, trace, *, spans=1, aged=True, attributes=None):
        for span in range(1, spans + 1):
            request = request_for(trace=trace, span=span, parent=1 if span > 1 else None)
            self.store.insert(decode(request.SerializeToString())[0])
        if aged:
            with self.store.connection() as connection:
                connection.execute(sql.SQL("""
                    UPDATE {} SET received_at = '2000-01-01', attributes = attributes || %s::jsonb
                    WHERE trace_id = %s
                """).format(self.store.relation("spans")), (Jsonb(attributes or {}), f"{trace:032x}"))

    def create_recovery_database(self):
        name = "aegis_recovery_" + uuid4().hex
        with psycopg.connect(DATABASE, autocommit=True) as connection:
            connection.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        self.addCleanup(self.drop_recovery_database, name)
        return name, make_conninfo(DATABASE, dbname=name)

    @staticmethod
    def drop_recovery_database(name):
        with psycopg.connect(DATABASE, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))

    @staticmethod
    def client(store):
        return TestClient(create_app(store, api_token="synthetic-query",
                                    approval_request_token="synthetic-request",
                                    approval_review_token="synthetic-review",
                                    approval_execution_token="synthetic-execution"))

    def test_preflight_migration_and_authenticated_summary(self):
        with self.client(self.store) as client:
            path = "/api/v1/maintenance"
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get(path, headers=REVIEW).status_code, 401)
            self.assertEqual(client.get(path, headers=QUERY).json()["status"], "uninitialized")
            self.store.migrate()
            self.seed(1)
            with self.store.connection() as connection:
                remove_maintenance(connection, self.schema)
            status = client.get(path, headers=QUERY).json()
            self.assertEqual((status["status"], status["applied_versions"]), ("migration_required", [1, 2, 3, 4, 5]))
            self.assertEqual(client.get("/health/ready").status_code, 503)
            self.store.migrate()
            self.store.migrate()
            result = client.get(path, headers=QUERY)
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(result.headers["vary"], "Authorization")
            status = result.json()
            self.assertEqual(status["status"], "ready")
            self.assertTrue(status["oldest_received_at"].startswith("2000-01-01"))
            self.assertGreater(status["span_storage_bytes"], 0)
            self.assertNotIn("database", status)
            self.assertNotIn("schema", status)
            self.assertEqual(client.post(path, headers=QUERY).status_code, 405)
            with self.store.connection() as connection:
                connection.execute(sql.SQL("INSERT INTO {} VALUES (99)").format(self.store.relation("schema_version")))
            self.assertEqual(client.get(path, headers=QUERY).json()["status"], "unsupported_schema")
            with self.assertRaises(StorageError):
                self.store.migrate()

    def test_whole_trace_batches_keep_mixed_age_and_governance(self):
        self.store.migrate()
        self.seed(1, spans=2)
        self.seed(2)
        self.seed(3, attributes={"aegis.action.id": "a" * 32})
        self.seed(4, attributes={"aegis.mapping.version": "aegis.governance.v2"})
        self.seed(5, spans=2)
        self.store.insert(decode(request_for(trace=5, span=3, parent=1).SerializeToString())[0])
        self.seed(6)
        self.store.create_reviewed({**payload("b" * 32), "trace_id": f"{6:032x}", "span_id": f"{1:016x}"})

        preview = preview_retention(self.store, BEFORE, 1)
        self.assertEqual((preview["span_count"], preview["trace_count"], preview["protected_traces"],
                          preview["eligible_traces"]), (2, 1, 3, 2))
        receipt = apply_retention(self.store, preview["id"])
        self.assertEqual(apply_retention(self.store, preview["id"]), receipt)
        self.assertIsNone(self.store.trace_detail(f"{1:032x}"))
        self.assertEqual(self.store.trace_detail(f"{5:032x}")["trace"]["span_count"], 3)
        for trace in (2, 3, 4, 6):
            self.assertIsNotNone(self.store.trace_detail(f"{trace:032x}"))
        summary = inspect_storage(self.store)
        self.assertEqual(summary["last_retention"]["id"], receipt["id"])
        self.assertEqual(retention_history(self.store, 1), [summary["last_retention"]])
        self.assertEqual(self.store.list_reviewed()["total"], 1)

    def test_expired_changed_and_busy_previews_cannot_delete(self):
        self.store.migrate()
        self.seed(1)
        first = preview_retention(self.store, BEFORE, 5)
        with self.store.connection() as connection:
            connection.execute(sql.SQL("LOCK TABLE {} IN ROW EXCLUSIVE MODE").format(self.store.relation("spans")))
            with self.assertRaisesRegex(MaintenanceError, "database_busy"):
                apply_retention(self.store, first["id"])
        self.store.create_reviewed({**payload("a" * 32), "trace_id": f"{1:032x}", "span_id": f"{1:016x}"})
        with self.assertRaisesRegex(MaintenanceError, "preview_changed"):
            apply_retention(self.store, first["id"])
        self.seed(2)
        second = preview_retention(self.store, BEFORE, 5)
        self.store.insert(decode(request_for(trace=2, span=2, parent=1).SerializeToString())[0])
        with self.assertRaisesRegex(MaintenanceError, "preview_changed"):
            apply_retention(self.store, second["id"])
        self.seed(3)
        third = preview_retention(self.store, BEFORE, 5)
        with self.store.connection() as connection:
            connection.execute(sql.SQL("""
                UPDATE {} SET created_at = '2000-01-01', expires_at = '2000-01-02' WHERE id = %s
            """).format(self.store.relation("retention_runs")), (third["id"],))
        with self.assertRaisesRegex(MaintenanceError, "preview_expired"):
            apply_retention(self.store, third["id"])
        self.assertEqual(self.store.list_traces()["total"], 3)
        self.assertIsNone(inspect_storage(self.store)["last_retention"])

    def test_failed_receipt_rolls_back_deleted_spans(self):
        self.store.migrate()
        self.seed(1, spans=2)
        preview = preview_retention(self.store, BEFORE, 1)
        table = self.store.relation("retention_runs")
        function = self.store.relation("fail_synthetic_receipt")
        with self.store.connection() as connection:
            connection.execute(sql.SQL("""
                CREATE FUNCTION {}() RETURNS trigger LANGUAGE plpgsql AS $test$
                BEGIN RAISE EXCEPTION 'Synthetic storage fault'; END;
                $test$
            """).format(function))
            connection.execute(sql.SQL("""
                CREATE TRIGGER fail_synthetic_receipt BEFORE UPDATE ON {}
                FOR EACH STATEMENT EXECUTE FUNCTION {}()
            """).format(table, function))
        with self.assertRaises(StorageError):
            apply_retention(self.store, preview["id"])
        self.assertEqual(self.store.trace_detail(f"{1:032x}")["trace"]["span_count"], 2)
        self.assertEqual(retention_history(self.store, 1), [])
        with self.store.connection() as connection:
            connection.execute(sql.SQL("DROP TRIGGER fail_synthetic_receipt ON {}").format(table))
        self.assertEqual(apply_retention(self.store, preview["id"])["span_count"], 2)

    def test_oversized_trace_stays_intact_and_small_batch_can_advance(self):
        self.store.migrate()
        self.seed(1)
        self.seed(2)
        spans = self.store.relation("spans")
        with self.store.connection() as connection:
            connection.execute(sql.SQL("""
                INSERT INTO {} (
                    trace_id, span_id, name, operation, kind, status, service_name,
                    start_time_ns, end_time_ns, resource, scope, attributes, events,
                    resource_schema_url, scope_schema_url, received_at
                )
                SELECT trace_id, lpad(to_hex(number), 16, '0'), name, operation, kind, status, service_name,
                    start_time_ns, end_time_ns, resource, scope, attributes, events,
                    resource_schema_url, scope_schema_url, received_at
                FROM {} CROSS JOIN generate_series(2, 10001) AS number WHERE trace_id = %s
            """).format(spans, spans), (f"{1:032x}",))
        plan = preview_retention(self.store, BEFORE, 2)
        self.assertEqual((plan["eligible_traces"], plan["oversized_traces"], plan["trace_count"]), (2, 1, 1))
        self.assertEqual(apply_retention(self.store, plan["id"])["span_count"], 1)
        self.assertEqual(self.store.list_traces()["items"][0]["span_count"], 10001)

    def test_backup_restore_and_review_execution_remains_blocked(self):
        self.store.migrate()
        self.seed(1)
        self.seed(2, aged=False)
        applied = apply_retention(self.store, preview_retention(self.store, BEFORE, 5)["id"])
        available, claimed = payload("a" * 32), payload("b" * 32)
        for review in (available, claimed):
            self.store.create_reviewed(review)
            self.store.decide_reviewed(review["action_id"], "approved", review["review_digest"], "local-reviewer")
        claim = {key: value for key, value in claimed.items() if key not in (
            "action_id", "arguments", "trace_id", "span_id", "review_arguments",
        )}
        claim["claim_id"] = "c" * 32
        self.store.claim_reviewed(claimed["action_id"], claim, "local-executor")
        self.store.reconcile_action(claimed["action_id"], {
            "expected_revision": 0, "request_id": uuid4().hex, "conclusion": "inconclusive",
            "evidence": "Synthetic verification of the original external record.",
        }, "local-reviewer")

        target_name, target_url = self.create_recovery_database()
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "package"
            manifest = create_backup(self.store, output)
            archive = output / ARCHIVE_NAME
            self.assertEqual(check_backup(archive), manifest)
            self.assertEqual({key: value["rows"] for key, value in manifest["tables"].items()},
                             {"spans": 1, "approvals": 2, "reviewed_actions": 2,
                              "action_reconciliations": 1, "retention_runs": 1})
            # The live action advanced after the backup, so a writable restore would revive an old approval.
            advanced_claim = {**claim, "claim_id": "e" * 32}
            self.store.claim_reviewed(available["action_id"], advanced_claim, "local-executor")
            self.store.complete_reviewed(available["action_id"], advanced_claim["claim_id"], "completed", "local-executor")
            self.assertEqual(restore_backup(archive, target_url, target_name)["rows"]["reviewed_actions"], 2)
            with self.assertRaisesRegex(MaintenanceError, "recovery_database_not_empty"):
                restore_backup(archive, target_url, target_name)

        restored = PostgresSpanStore(target_url, self.schema)
        restored.migrate()
        restored.ping()
        self.assertEqual(restored.trace_detail(f"{2:032x}"), self.store.trace_detail(f"{2:032x}"))
        original = self.store.action_evidence(claimed["action_id"])
        recovered = restored.action_evidence(claimed["action_id"])
        for detail in (original, recovered):
            detail.pop("observed_at")  # Query time is evaluated against each database's current clock.
        self.assertEqual(recovered, original)
        with self.assertRaisesRegex(MaintenanceError, "recovery_read_only"):
            apply_retention(restored, applied["id"])
        with self.assertRaises(StorageError):
            restored.claim_reviewed(available["action_id"], {**claim, "claim_id": "d" * 32}, "local-executor")
        with self.assertRaises(ApprovalConflict):
            restored.claim_reviewed(claimed["action_id"], claim, "local-executor")
        with self.client(restored) as client:
            status = client.get("/api/v1/maintenance", headers=QUERY).json()
            self.assertEqual(status["status"], "recovery_read_only")
            self.assertEqual(status["last_retention"]["id"], str(applied["id"]))
            self.assertEqual(client.post("/v1/traces", content=request_for(trace=3).SerializeToString(),
                                         headers={**QUERY, "Content-Type": "application/x-protobuf"}).status_code, 503)
            response = client.post(f"/api/v1/reviewed-actions/{available['action_id']}/claim",
                                   headers=EXECUTION, json={**claim, "claim_id": "d" * 32})
            self.assertEqual(response.status_code, 503)
        self.assertEqual(restored.list_traces()["total"], 1)
        self.assertEqual(restored.list_reviewed(action_id=available["action_id"])["items"][0]["execution_state"], "available")

    def test_wrong_target_bad_archive_and_cli_confirmation(self):
        self.store.migrate()
        self.seed(1)
        target_name, target_url = self.create_recovery_database()
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "package"
            create_backup(self.store, output)
            archive = output / ARCHIVE_NAME
            with self.assertRaisesRegex(MaintenanceError, "output_exists"):
                create_backup(self.store, output)
            with self.assertRaisesRegex(MaintenanceError, "wrong_recovery_database"):
                restore_backup(archive, DATABASE, target_name)
            damaged = Path(temp) / "damaged.zip"
            with zipfile.ZipFile(archive) as source, zipfile.ZipFile(damaged, "w") as destination:
                for name in source.namelist():
                    content = source.read(name)
                    if name == "manifest.json":
                        manifest = json.loads(content)
                        manifest["tables"]["reviewed_actions"]["sha256"] = "0" * 64
                        content = json.dumps(manifest)
                    destination.writestr(name, content)
            with self.assertRaisesRegex(MaintenanceError, "archive_integrity"):
                check_backup(damaged)
            with self.assertRaisesRegex(MaintenanceError, "archive_integrity"):
                restore_backup(damaged, target_url, target_name)
            target = PostgresSpanStore(target_url, self.schema)
            self.assertEqual(inspect_storage(target)["status"], "uninitialized")
            with target.connection() as migration:
                migration.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (target.migration_lock,))
                with self.assertRaisesRegex(MaintenanceError, "database_busy"):
                    restore_backup(archive, target_url, target_name)
            result = subprocess.run([
                sys.executable, "-m", "aegis_collector", "maintenance", "restore", str(archive),
                "--confirm-database", target_name,
            ], env={**os.environ, "AEGIS_RESTORE_DATABASE_URL": target_url}, cwd=ROOT,
                capture_output=True, text=True, check=True, timeout=30)
            self.assertEqual(json.loads(result.stdout)["status"], "recovery_read_only")
            self.assertEqual(self.store.list_traces()["total"], 1)
