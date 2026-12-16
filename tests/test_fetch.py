"""Test del download SITG senza rete: indirizzi di riserva e nomi dei campi in maiuscolo/minuscolo.

Esegui dalla cartella del progetto:  python -m unittest discover -s tests -v
"""
import unittest
from unittest import mock

from etl import fetch


class ResolveLayer(unittest.TestCase):
    def test_falls_back_to_old_address(self):
        new, old = "https://x/NEW/FeatureServer", "https://x/Hosted/OLD/FeatureServer"

        def fake_get(url, params, retries=5):
            if url.startswith(new):
                raise RuntimeError({"code": 404, "message": "Service not found"})
            if url == old:
                return {"layers": [{"id": 0}]}
            return {"fields": [{"name": "objectid", "type": "oid"}]}

        with mock.patch.object(fetch, "_get", side_effect=fake_get):
            url, info = fetch.resolve_layer([new, old])
        self.assertEqual(url, old + "/0")
        self.assertEqual(info["fields"][0]["name"], "objectid")

    def test_uses_first_layer_id(self):
        def fake_get(url, params, retries=5):
            return {"layers": [{"id": 3}]} if url.endswith("FeatureServer") else {"fields": []}

        with mock.patch.object(fetch, "_get", side_effect=fake_get):
            url, _ = fetch.resolve_layer(["https://x/A/FeatureServer"])
        self.assertTrue(url.endswith("/3"))

    def test_all_addresses_down(self):
        with mock.patch.object(fetch, "_get", side_effect=RuntimeError("404")):
            with self.assertRaises(RuntimeError):
                fetch.resolve_layer(["https://x/A/FeatureServer", "https://x/B/FeatureServer"])


class FieldNames(unittest.TestCase):
    INFO = {"fields": [{"name": "OBJECTID", "type": "oid"}, {"name": "EGID", "type": "double"},
                       {"name": "INDICE", "type": "double"}]}

    def test_schema_check_ignores_case(self):
        fetch.check_schema(self.INFO, {"objectid", "egid", "indice"})
        with self.assertRaises(RuntimeError):
            fetch.check_schema(self.INFO, {"objectid", "sre"})

    def test_attributes_come_back_lowercase(self):
        fmap = fetch.field_map(self.INFO)
        pages = [{"count": 1},
                 {"features": [{"attributes": {"OBJECTID": 7, "EGID": 123.0, "INDICE": 410.5}}]}]
        with mock.patch.object(fetch, "_get", side_effect=pages):
            rows = fetch.fetch_attributes("https://x/L/0", ["objectid", "egid", "indice", "sre"], 1000, fmap)
        self.assertEqual(rows, [{"objectid": 7, "egid": 123.0, "indice": 410.5, "sre": None}])


if __name__ == "__main__":
    unittest.main()
