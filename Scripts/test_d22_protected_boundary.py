#!/usr/bin/env python3
"""Mission 222: mutation tests for deferred protected-boundary design evidence."""
from __future__ import annotations

import copy
from pathlib import Path
import tempfile
import unittest

import check_d22_protected_boundary as gate


class ProtectedBoundaryCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = gate.load_candidate()

    def invalid(self, mutate):
        changed = copy.deepcopy(self.document)
        mutate(changed)
        with self.assertRaises(ValueError):
            gate.validate_candidate(changed)

    def test_candidate_is_complete_and_explicitly_unapproved(self):
        self.assertTrue(gate.validate_candidate(self.document))
        self.assertTrue(gate.validate_sources())
        self.assertEqual("draft-not-authorized", self.document["status"])
        self.assertEqual("absent", self.document["databaseRoleProof"])
        self.assertEqual("not-run-pending-maintainer", self.document["twoTenantProof"])
        self.assertEqual(8, len(self.document["roles"]))
        self.assertEqual(12, len(self.document["testPlan"]))

    def test_approval_or_proof_cannot_be_forged(self):
        for key, value in (
            ("status", "approved"),
            ("status", "ratified"),
            ("runtimeProof", "passed"),
            ("databaseRoleProof", "verified"),
            ("twoTenantProof", "passed"),
            ("externalConformance", "passed"),
            ("normativeChange", True),
            ("ownerDecisionRequired", False),
            ("decisionId", "D-24"),
            ("scope", "production"),
            ("baselineCommit", "unreviewed"),
        ):
            with self.subTest(key=key, value=value):
                self.invalid(lambda d: d.update({key: value}))

    def test_privileged_role_attributes_cannot_be_added(self):
        for role_name in gate.ROLE_NAMES:
            for field in ("superuser", "createdb", "createrole",
                          "replication", "bypassRls"):
                with self.subTest(role=role_name, field=field):
                    self.invalid(lambda d: next(
                        x for x in d["roles"] if x["name"] == role_name
                    ).update({field: True}))
        self.invalid(lambda d: next(
            x for x in d["roles"] if x["name"] == "genx_schema_owner"
        ).update(login=True))
        self.invalid(lambda d: next(
            x for x in d["roles"] if x["name"] == "genx_recovery_function_owner"
        ).update(tableOwner=True))
        self.invalid(lambda d: next(
            x for x in d["roles"] if x["name"] == "genx_recovery_executor"
        ).update(directDml="full-table-update"))
        self.invalid(lambda d: next(
            x for x in d["roles"] if x["name"] == "genx_api_runtime"
        ).update(ownerRoleMemberships=["genx_schema_owner"]))

    def test_protected_routine_cannot_lose_mandatory_controls(self):
        for field, value in (
            ("securityMode", "SECURITY INVOKER"),
            ("ownerNoLogin", False),
            ("ownerNotTableOwner", False),
            ("ownerNoBypassRls", False),
            ("fixedSafeSearchPath", False),
            ("schemaQualifiedObjects", False),
            ("revokePublicExecuteInCreationTransaction", False),
            ("executeGrantedOnlyTo", "PUBLIC"),
            ("requiresIndependentAuthorizationGrant", False),
            ("requiresIndependentReceiverEvidence", False),
            ("singleUseConsumptionAtomic", False),
            ("tenantDerivedFromStoredBusinessEffect", False),
            ("sourceReceiverBindingCompared", False),
            ("deadLetterStateRequired", False),
            ("setsDelivered", True),
        ):
            with self.subTest(field=field, value=value):
                self.invalid(lambda d: d["procedure"].update({field: value}))
        self.invalid(lambda d: d["procedure"]["mustNotAccept"].remove(
            "caller_authorized_boolean"))

    def test_test_plan_cannot_be_marked_executed_or_reduced(self):
        self.invalid(lambda d: d.update(testStatus="passed"))
        self.invalid(lambda d: d["testPlan"].pop())

    def test_d22_approval_cannot_be_inferred(self):
        for index in range(5):
            self.invalid(lambda d: d["decisionGates"][index].update(
                ownerApproval="approved"))
            self.invalid(lambda d: d["decisionGates"].pop(index))

    def test_duplicate_json_keys_are_rejected(self):
        source = gate.FIXTURE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.json"
            path.write_text(source.replace(
                '"status": "draft-not-authorized",',
                '"status": "draft-not-authorized", "status": "approved",', 1),
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON property"):
                gate.load_candidate(path)

    def test_superuser_classification_is_bound_to_workflow(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for rel in gate.SOURCE_REFERENCES:
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text((gate.ROOT / rel).read_text(encoding="utf-8"),
                               encoding="utf-8")
            self.assertTrue(gate.validate_sources(root))
            path = root / ".github/workflows/genx-persistent-idempotency.yml"
            path.write_text(path.read_text(encoding="utf-8").replace(
                "POSTGRES_USER: genx_test", "POSTGRES_USER: restricted_test", 1),
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "bootstrap user changed"):
                gate.validate_sources(root)

    def test_adding_role_or_rls_ddl_invalidates_current_state_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for rel in gate.SOURCE_REFERENCES:
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text((gate.ROOT / rel).read_text(encoding="utf-8"),
                               encoding="utf-8")
            migration = root / "migrations/0004_reference_outbox_recovery.sql"
            migration.write_text(
                migration.read_text(encoding="utf-8")
                + "\nGRANT UPDATE ON genx_reference_outbox TO genx_api_runtime;\n",
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "role/grant/RLS/trigger"):
                gate.validate_sources(root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
