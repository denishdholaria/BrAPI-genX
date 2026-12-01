#!/usr/bin/env python3
"""Mission 213: refuse unhosted transactional-outbox reference test changes."""
from __future__ import annotations

import copy
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
POSTGRES = ROOT / ".github/workflows/genx-persistent-idempotency.yml"
REQUIRED_PATHS = frozenset((
    "src/brapi_genx/idempotency.py",
    "migrations/0001_idempotency_state.sql",
    "migrations/0007_idempotency_claim_fencing.sql",
    "Scripts/genx_test_server.py",
    "Scripts/idempotency/store.ts",
    "Scripts/idempotency/store.test.ts",
    "Scripts/verify_idempotency_multiprocess.py",
    "Scripts/test_idempotency_multiprocess_contract.py",
    "tests/test_idempotency_postgres.py",
    "tests/test_replay_boundary_postgres.py",
    "src/brapi_genx/reference_outbox.py",
    "migrations/0002_reference_transactional_outbox.sql",
    "tests/test_reference_outbox_postgres.py",
    "migrations/0003_reference_receiver_inbox.sql",
    "Scripts/reference_receiver.py",
    "tests/test_reference_receiver_postgres.py",
    "Scripts/reference_receiver_http.py",
    "tests/test_reference_receiver_http_postgres.py",
    "src/brapi_genx/reference_recovery.py",
    "migrations/0004_reference_outbox_recovery.sql",
    "tests/test_reference_recovery_postgres.py",
    "src/brapi_genx/reference_receipt_evidence.py",
    "migrations/0005_reference_receipt_evidence.sql",
    "Scripts/reference_recovery_audit.py",
    "tests/test_reference_receipt_evidence_postgres.py",
    "src/brapi_genx/reference_provenance.py",
    "src/brapi_genx/reference_provenance_review.py",
    "migrations/0006_reference_receipt_provenance.sql",
    "Scripts/reference_receiver_attest.py",
    "Scripts/reference_audit_witness.py",
    "Scripts/test_reference_provenance.py",
    "tests/test_reference_provenance_postgres.py",
    "src/brapi_genx/reference_trust_boundary.py",
    "src/brapi_genx/reference_trust_review.py",
    "Scripts/test_reference_trust_boundary.py",
    "tests/test_reference_trust_boundary_postgres.py",
    "tests/test_reference_reachability_postgres.py",
    ".github/workflows/genx-persistent-idempotency.yml",
))
REQUIRED_STEPS = (
    "python -m pytest tests/test_reference_outbox_postgres.py -q",
    "python -m pytest tests/test_reference_receiver_postgres.py -q",
    "python -m pytest tests/test_reference_receiver_http_postgres.py -q",
    "python -m pytest tests/test_reference_recovery_postgres.py -q",
    "python -m pytest tests/test_reference_receipt_evidence_postgres.py -q",
    "python -m pytest tests/test_reference_provenance_postgres.py -q",
    "python -m pytest tests/test_reference_trust_boundary_postgres.py -q",
    "python -m pytest tests/test_reference_reachability_postgres.py -q",
    "python -m pytest tests/test_idempotency_postgres.py -q",
    "python -m pytest tests/test_replay_boundary_postgres.py -q",
    "python Scripts/verify_idempotency_multiprocess.py --disposable-db",
    "bun test store.test.ts",
)


def problems(workflow: dict) -> list[str]:
    issues: list[str] = []
    triggers = workflow.get("on", workflow.get(True))
    if not isinstance(triggers, dict):
        return ["missing workflow triggers"]
    for event in ("push", "pull_request"):
        configuration = triggers.get(event)
        paths = (configuration or {}).get("paths") if isinstance(configuration, dict) else None
        if not isinstance(paths, list):
            issues.append(f"missing {event} paths")
            continue
        for needed in sorted(REQUIRED_PATHS - set(paths)):
            issues.append(f"{event} fails to watch {needed}")
    job = (workflow.get("jobs") or {}).get("real-postgresql-multiprocess")
    if not isinstance(job, dict):
        return issues + ["missing real PostgreSQL job"]
    postgres = (job.get("services") or {}).get("postgres")
    if not isinstance(postgres, dict) or postgres.get("image") != "postgres:16":
        issues.append("missing disposable PostgreSQL 16 service")
    receiver = (job.get("services") or {}).get("receiver")
    if (not isinstance(receiver, dict)
            or receiver.get("image") != "postgres:16"
            or "5433:5432" not in receiver.get("ports", [])):
        issues.append("missing independent receiver PostgreSQL 16 service")
    env = job.get("env") or {}
    if (env.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1"
            or not isinstance(env.get("GENX_IDEMPOTENCY_DSN"), str)
            or not env["GENX_IDEMPOTENCY_DSN"].startswith("postgresql://")):
        issues.append("missing explicit disposable database opt-in")
    if (env.get("GENX_RECEIVER_TEST_DATABASE_ISOLATED") != "1"
            or not isinstance(env.get("GENX_RECEIVER_DSN"), str)
            or not env["GENX_RECEIVER_DSN"].startswith("postgresql://")
            or env["GENX_RECEIVER_DSN"] == env.get("GENX_IDEMPOTENCY_DSN")
            or ":5433/" not in env["GENX_RECEIVER_DSN"]):
        issues.append("missing separate disposable receiver DSN")
    commands = "\n".join(
        step.get("run", "") for step in (job.get("steps") or [])
        if isinstance(step, dict) and isinstance(step.get("run"), str)
    )
    for command in REQUIRED_STEPS:
        if command not in commands:
            issues.append(f"missing required database check: {command}")
    return issues


class OutboxWorkflowScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load(POSTGRES.read_text(encoding="utf-8"))

    def test_real_postgres_workflow_is_complete(self):
        self.assertEqual(problems(self.workflow), [])

    def test_missing_source_watch_is_rejected(self):
        for event in ("push", "pull_request"):
            for needed in REQUIRED_PATHS:
                with self.subTest(event=event, needed=needed):
                    changed = copy.deepcopy(self.workflow)
                    changed.get("on", changed.get(True))[event]["paths"].remove(needed)
                    self.assertTrue(problems(changed))

    def test_missing_fault_tests_are_rejected(self):
        changed = copy.deepcopy(self.workflow)
        steps = changed["jobs"]["real-postgresql-multiprocess"]["steps"]
        target = next(step for step in steps
                      if step.get("run") == REQUIRED_STEPS[0])
        target["run"] = "echo skipped"
        self.assertTrue(problems(changed))

    def test_missing_recovery_suite_is_rejected(self):
        changed = copy.deepcopy(self.workflow)
        steps = changed["jobs"]["real-postgresql-multiprocess"]["steps"]
        target = next(step for step in steps if
                      step.get("run") == "python -m pytest tests/test_reference_recovery_postgres.py -q")
        target["run"] = "echo bypassed"
        self.assertTrue(problems(changed))

    def test_missing_receipt_evidence_suite_is_rejected(self):
        changed = copy.deepcopy(self.workflow)
        steps = changed["jobs"]["real-postgresql-multiprocess"]["steps"]
        target = next(step for step in steps if
                      step.get("run") ==
                      "python -m pytest tests/test_reference_receipt_evidence_postgres.py -q")
        target["run"] = "echo skipped"
        self.assertTrue(problems(changed))

    def test_missing_receiver_service_is_rejected(self):
        changed = copy.deepcopy(self.workflow)
        del changed["jobs"]["real-postgresql-multiprocess"]["services"]["receiver"]
        self.assertTrue(problems(changed))

    def test_same_receiver_and_sender_dsn_is_rejected(self):
        changed = copy.deepcopy(self.workflow)
        env = changed["jobs"]["real-postgresql-multiprocess"]["env"]
        env["GENX_RECEIVER_DSN"] = env["GENX_IDEMPOTENCY_DSN"]
        self.assertTrue(problems(changed))

    def test_non_disposable_database_setup_is_rejected(self):
        changed = copy.deepcopy(self.workflow)
        changed["jobs"]["real-postgresql-multiprocess"]["env"][
            "GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED"] = "0"
        self.assertTrue(problems(changed))


if __name__ == "__main__":
    unittest.main(verbosity=2)
