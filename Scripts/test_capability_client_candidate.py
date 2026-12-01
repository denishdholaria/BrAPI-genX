#!/usr/bin/env python3
"""Mutation tests for Mission 211's non-normative client negotiation preview."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import unittest

from capability_client_candidate import preview_capability

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "Specification" / "BrAPI-GenX" / "Conformance" / "fixtures"
TRUSTED = {
    "jobs": {
        "1.0": {
            "genxListJobs": ("GET", "/genx/v1/jobs"),
            "genxSubmitAsyncJob": ("POST", "/genx/v1/jobs"),
        }
    }
}
DEFAULT = object()
GET = {"operationId": "genxListJobs", "method": "GET", "route": "/genx/v1/jobs"}
POST = {"operationId": "genxSubmitAsyncJob", "method": "POST", "route": "/genx/v1/jobs"}


def fixture():
    return {
        "metadata": {"pagination": {}, "status": [], "datafiles": []},
        "result": {
            "calls": [],
            "brapiVersions": ["2.1", "3.0-draft"],
            "capabilities": [{
                "name": "jobs",
                "versions": ["1.0"],
                "methods": ["GET", "POST"],
                "operations": [copy.deepcopy(GET), copy.deepcopy(POST)],
                "jobTypes": ["analysis", "germplasm_search"],
                "scopes": ["jobs.read", "jobs.submit"],
            }],
            "authProfiles": [{"name": "oidc", "scopes": ["openid"]}],
        },
    }


class CapabilityClientCandidateTests(unittest.TestCase):
    def setUp(self):
        self.server = fixture()

    def preview(self, document=DEFAULT, *, cap="jobs", ver="1.0",
                operations=("genxListJobs",), job_type=None,
                trusted=TRUSTED, trusted_job_types=("analysis",)):
        return preview_capability(
            self.server if document is DEFAULT else document,
            cap, ver, operations, trusted,
            job_type=job_type, trusted_job_types=trusted_job_types,
        )

    def test_exact_known_operation_returns_only_trusted_route(self):
        offered = self.preview(operations=("genxSubmitAsyncJob", "genxListJobs"))
        self.assertTrue(offered.can_attempt, offered.reason)
        self.assertEqual(offered.reason, "advertised-contract-match-only")
        self.assertEqual(offered.trusted_operations, (
            ("genxSubmitAsyncJob", "POST", "/genx/v1/jobs"),
            ("genxListJobs", "GET", "/genx/v1/jobs"),
        ))

    def test_server_advertisement_is_not_authorization(self):
        self.server["result"]["capabilities"][0]["scopes"] = ["administrator", "*"]
        self.server["result"]["authProfiles"] = [{"name": "none", "scopes": []}]
        self.assertEqual(self.preview().reason, "advertised-contract-match-only")
        self.assertFalse(hasattr(self.preview(), "authorized"))

    def test_unknown_extra_capability_is_ignored(self):
        self.server["result"]["capabilities"].append({"name": "future", "versions": []})
        self.assertTrue(self.preview().can_attempt)

    def test_missing_capability_is_not_inferred(self):
        self.server["result"]["capabilities"] = []
        self.assertEqual(self.preview().reason, "not-advertised")

    def test_legacy_server_does_not_advertise_genx(self):
        self.server["result"].pop("capabilities")
        self.assertEqual(self.preview().reason, "legacy-only")

    def test_repository_legacy_fixture_not_upgraded_to_genx(self):
        legacy = json.loads((CONF / "serverinfo_v21_only.json").read_text())
        self.assertFalse(self.preview(legacy).can_attempt)

    def test_repository_server_info_fixture_lacks_operation_map(self):
        reviewed = json.loads((CONF / "serverinfov3.json").read_text())
        self.assertEqual(self.preview(reviewed).reason, "operation-map-absent")

    def test_unknown_or_incompatible_version_is_not_guessed(self):
        for token in ("1", "1.0.0", "1.1", "1.0-draft"):
            with self.subTest(token=token):
                self.assertEqual(self.preview(ver=token).reason, "unknown-local-contract")
        self.server["result"]["capabilities"][0]["versions"] = ["2.0"]
        self.assertEqual(self.preview().reason, "version-not-advertised")

    def test_malformed_duplicate_version_and_name_rejected(self):
        cap = self.server["result"]["capabilities"][0]
        for versions in (["1.0", "1.0"], ["1.0", ""], ["1.0", 5], "1.0"):
            with self.subTest(versions=versions):
                cap["versions"] = versions
                self.assertEqual(self.preview().reason, "invalid-version-tokens")
        cap["versions"] = ["1.0"]
        self.server["result"]["capabilities"].append(copy.deepcopy(cap))
        self.assertEqual(self.preview().reason, "duplicate-or-invalid-capability")

    def test_duplicate_operation_id_rejected(self):
        cap = self.server["result"]["capabilities"][0]
        cap["operations"].append(copy.deepcopy(GET))
        self.assertEqual(self.preview().reason, "invalid-operation-map")

    def test_wrong_route_or_method_never_used(self):
        cap = self.server["result"]["capabilities"][0]
        cap["operations"][0]["route"] = "/genx/v1/evil"
        self.assertEqual(self.preview().reason, "route-or-method-mismatch")
        cap["operations"][0]["route"] = "/genx/v1/jobs"
        cap["operations"][0]["method"] = "DELETE"
        cap["methods"] = ["DELETE", "POST"]
        self.assertEqual(self.preview().reason, "route-or-method-mismatch")

    def test_unrequested_known_operation_spoof_is_rejected(self):
        self.server["result"]["capabilities"][0]["operations"][1]["route"] = "/genx/v1/shadow"
        self.assertEqual(self.preview().reason, "route-or-method-mismatch")

    def test_non_genx_or_query_route_is_invalid(self):
        cap = self.server["result"]["capabilities"][0]
        for route in ("/jobs", "https://example.org/jobs", "/genx/v1/jobs?x=1",
                      "/genx/v1/jobs#fragment"):
            with self.subTest(route=route):
                cap["operations"][0]["route"] = route
                self.assertEqual(self.preview().reason, "invalid-operation-map")

    def test_method_summary_never_locates_routes(self):
        cap = self.server["result"]["capabilities"][0]
        cap.pop("operations")
        self.assertEqual(self.preview().reason, "operation-map-absent")
        cap["operations"] = [copy.deepcopy(GET), copy.deepcopy(POST)]
        cap["methods"] = ["GET"]
        self.assertEqual(self.preview().reason, "method-summary-mismatch")

    def test_unknown_operation_id_cannot_expand_local_contract(self):
        cap = self.server["result"]["capabilities"][0]
        cap["operations"].append({
            "operationId": "futureAdmin", "method": "GET",
            "route": "/genx/v1/internal",
        })
        self.assertTrue(self.preview().can_attempt)
        self.assertEqual(self.preview(operations=("futureAdmin",)).reason, "operation-not-agreed")

    def test_job_type_requires_both_local_and_advertised_support(self):
        self.assertTrue(self.preview(job_type="analysis").can_attempt)
        self.assertEqual(
            self.preview(job_type="germplasm_search").reason, "job-type-not-agreed"
        )
        self.assertEqual(self.preview(job_type="Analysis").reason, "job-type-not-agreed")
        self.assertEqual(self.preview(job_type="export").reason, "job-type-not-agreed")

    def test_missing_or_malformed_job_type_list_fails_closed(self):
        cap = self.server["result"]["capabilities"][0]
        for value in (None, [], ["analysis", "analysis"], ["analysis", 42], "analysis"):
            with self.subTest(value=value):
                if value is None:
                    cap.pop("jobTypes", None)
                else:
                    cap["jobTypes"] = value
                self.assertEqual(self.preview(job_type="analysis").reason,
                                 "job-types-not-advertised")

    def test_invalid_client_contract_is_not_trusted(self):
        self.assertEqual(self.preview(trusted={}).reason, "unknown-local-contract")
        self.assertEqual(self.preview(operations=("fake",)).reason, "operation-not-agreed")
        self.assertEqual(self.preview(operations=()).reason, "invalid-client-request")
        self.assertEqual(self.preview(trusted={"jobs": {"1.0": {
            "genxListJobs": ("GET", 42)}}}).reason, "invalid-local-contract")

    def test_malformed_server_document_fails_closed(self):
        for document in (None, [], {}, {"result": {}},
                         {"result": {"calls": [], "capabilities": "jobs"}}):
            with self.subTest(document=document):
                self.assertFalse(self.preview(document).can_attempt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
