#!/usr/bin/env python3
"""Mission 204: demonstrate source-exact page checks reject corrupt evidence."""
from __future__ import annotations
import copy
import unittest
from verify_filtered_collection_source_integrity import verify_exact_page


class FilteredCollectionMutationTests(unittest.TestCase):
    @staticmethod
    def examples():
        return [
            {"matrixDbId": "authority:matrix:a", "variantSetDbId": "VS_A",
             "format": "VCF", "fileDigest": "digest-one",
             "provenance": {"algorithm": "assembler",
                            "inputsDigest": "original-a"}},
            {"packageDbId": "authority:package:b", "license": "CC-BY-4.0",
             "accessRights": "open",
             "identifiers": [{"type": "DOI", "value": "10.1000/original"}],
             "provenance": {"inputsDigest": "original-b"}},
            {"entryDbId": "LEDGER-0003", "seedLotDbId": "LOT-A",
             "entryType": "move", "position": 2,
             "quantity": "33.000", "idempotencyKey": "source-key",
             "provenance": {"inputsDigest": "original-c"}},
        ]

    @staticmethod
    def response(sources, page=0, size=2):
        count = len(sources)
        return {"metadata": {"pagination": {
            "totalCount": count, "pageSize": size, "currentPage": page,
            "totalPages": (count + size - 1) // size if count else 0}},
            "result": {"data": copy.deepcopy(
                sources[page * size:(page + 1) * size])}}

    def assert_invalid(self, mutate, page=0, size=2):
        sources = self.examples()
        response = self.response(sources, page, size)
        mutate(response)
        with self.assertRaises(AssertionError):
            verify_exact_page(response, sources, page, size)

    def test_uncorrupted_source_pages_are_accepted(self):
        sources = self.examples()
        for page in (0, 1, 2):
            with self.subTest(page=page):
                verify_exact_page(self.response(sources, page), sources, page, 2)
        verify_exact_page(self.response([], 0, 1), [], 0, 1)

    def test_nested_provenance_and_identifiers_not_discarded(self):
        self.assert_invalid(lambda r: r["result"]["data"][0]["provenance"].pop("inputsDigest"))
        self.assert_invalid(lambda r: r["result"]["data"][1]["provenance"].update(
            inputsDigest="mutated"))
        self.assert_invalid(lambda r: r["result"]["data"][1]["identifiers"][0].update(
            value="10.1000/other"))
        self.assert_invalid(lambda r: r["result"]["data"][0].update(
            fileDigest="substituted"))

    def test_source_identity_type_and_position_changes_rejected(self):
        self.assert_invalid(lambda r: r["result"]["data"][0].update(
            matrixDbId="authority:matrix:other"))
        self.assert_invalid(lambda r: r["result"]["data"][1].update(
            accessRights="restricted"))
        self.assert_invalid(lambda r: r["result"]["data"].reverse())
        self.assert_invalid(lambda r: r["result"]["data"].append(
            copy.deepcopy(r["result"]["data"][0])))
        self.assert_invalid(lambda r: r["result"]["data"].pop())
        self.assert_invalid(lambda r: r["result"]["data"][0].update(
            invented="not-in-original"))
        self.assert_invalid(lambda r: r["result"]["data"][0].clear())
        self.assert_invalid(lambda r: r["result"]["data"][0].update(
            entryDbId="other", seedLotDbId="LOT-B", position=0), page=1)
        self.assert_invalid(lambda r: r["result"]["data"][0].update(
            idempotencyKey="foreign"), page=1)
        self.assert_invalid(lambda r: r["result"]["data"][0].update(
            provenance={"inputsDigest": "other"}), page=1)

    def test_every_pagination_coordinate_and_count_is_verified(self):
        for field, wrong in (("totalCount", 4), ("totalPages", 7),
                             ("currentPage", 1), ("pageSize", 3),
                             ("totalCount", True), ("totalPages", 1.0),
                             ("pageSize", "2")):
            with self.subTest(field=field, wrong=wrong):
                self.assert_invalid(
                    lambda r: r["metadata"]["pagination"].update({field: wrong}))
        self.assert_invalid(lambda r: r["metadata"].pop("pagination"))
        self.assert_invalid(lambda r: r["result"].pop("data"))
        self.assert_invalid(lambda r: r.update(result=None))

    def test_wrong_page_selection_and_empty_range_detected(self):
        self.assert_invalid(lambda r: r["result"]["data"].insert(
            0, copy.deepcopy(self.examples()[0])), page=2)
        self.assert_invalid(lambda r: r["result"]["data"].append(
            copy.deepcopy(self.examples()[0])), page=1)
        self.assert_invalid(lambda r: r["result"].update(data=[]))

    def test_invalid_expectation_is_never_silently_accepted(self):
        sources = self.examples()
        body = self.response(sources)
        for coords in ((-1, 2), (0, 0), (True, 2), (0, True)):
            with self.subTest(coords=coords):
                with self.assertRaises(AssertionError):
                    verify_exact_page(body, sources, *coords)


if __name__ == "__main__":
    unittest.main()
