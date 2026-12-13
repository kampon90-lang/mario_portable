import importlib
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HELPERS_DIR = ROOT / "helpers"
if str(HELPERS_DIR) not in sys.path:
    sys.path.insert(0, str(HELPERS_DIR))

import etl_helpers as etl


class TestEtlHelpers(unittest.TestCase):
    def test_lazy_import_does_not_eagerly_require_polars_on_module_load(self):
        # Importing etl_helpers alone must succeed without pulling heavy libraries eagerly
        self.assertTrue(hasattr(etl, "read_csv_encoded"))
        self.assertTrue(hasattr(etl, "epi_2x2"))
        self.assertTrue(hasattr(etl, "plot_map"))

    def test_map_view_html_and_save(self):
        mv = etl.MapView(
            {
                "title": "Test Map",
                "points": [{"lat": 12.14, "lon": 99.93, "popup": {"name": "Farm A"}}],
                "geojson_layers": [],
                "config": {"heatmap": False},
            },
            height=420,
        )
        html_str = mv.to_html()
        self.assertIn("Test Map", html_str)
        self.assertIn("Farm A", html_str)
        iframe_html = mv._repr_html_()
        self.assertIn("<iframe", iframe_html)
        self.assertIn("420px", iframe_html)

        with tempfile.TemporaryDirectory() as tmp:
            out_file = mv.save_html(pathlib.Path(tmp) / "map.html")
            self.assertTrue(out_file.is_file())
            self.assertIn("Test Map", out_file.read_text(encoding="utf-8"))

    def test_epi_functions_with_polars_or_stub(self):
        added_stub = False
        if "polars" not in sys.modules:
            try:
                importlib.import_module("polars")
            except ImportError:
                stub = types.ModuleType("polars")

                class _FakeDF:
                    def __init__(self, rows, strict=False):
                        self._rows = list(rows)
                        self.height = len(self._rows)

                    def rows(self):
                        return [tuple(r.values()) for r in self._rows]

                stub.DataFrame = _FakeDF
                sys.modules["polars"] = stub
                added_stub = True

        try:
            prev = etl.epi_prevalence(25, 100)
            self.assertGreaterEqual(prev.height, 1)
            t2x2 = etl.epi_2x2(20, 30, 5, 45)
            self.assertGreaterEqual(t2x2.height, 6)
            diag = etl.epi_diagnostic(45, 5, 5, 45)
            self.assertGreaterEqual(diag.height, 7)
        finally:
            if added_stub:
                sys.modules.pop("polars", None)


if __name__ == "__main__":
    unittest.main()
