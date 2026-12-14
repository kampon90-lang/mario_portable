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


    def test_cols_helper_autocomplete_thai_messy_and_lazy(self):
        added_stub = False
        if "polars" not in sys.modules:
            try:
                importlib.import_module("polars")
            except ImportError:
                stub = types.ModuleType("polars")

                class _FakeExpr:
                    def __init__(self, name):
                        self.name = name

                class _FakeDF:
                    def __init__(self, cols_list, dtypes_list=None):
                        self.columns = list(cols_list)
                        self.dtypes = list(dtypes_list or ["String"] * len(cols_list))

                class _FakeSchema:
                    def __init__(self, cols_list):
                        self._c = list(cols_list)

                    def names(self):
                        return self._c

                    def dtypes(self):
                        return ["Int64"] * len(self._c)

                class _FakeLazyFrame:
                    def __init__(self, cols_list):
                        self._c = list(cols_list)

                    def collect_schema(self):
                        return _FakeSchema(self._c)

                stub.col = lambda name: _FakeExpr(name)
                stub.DataFrame = _FakeDF
                stub.LazyFrame = _FakeLazyFrame
                sys.modules["polars"] = stub
                added_stub = True

        try:
            import polars as pl

            sample_cols = [
                "farm_id",
                "ตำบล",
                "monthly share %",
                "2026-Q1",
                "class",
                "items",
                "a-b",
                "a b",
            ]
            c = etl.cols(sample_cols)
            self.assertEqual(len(c), len(sample_cols))
            self.assertIn("farm_id", dir(c))
            self.assertIn("ตำบล", dir(c))
            self.assertIn("monthly_share", dir(c))
            self.assertIn("c_2026_Q1", dir(c))
            self.assertIn("c_class", dir(c))
            self.assertIn("items", dir(c))
            self.assertIn("a_b", dir(c))
            self.assertIn("a_b_2", dir(c))
            self.assertTrue("monthly share %" in c)
            self.assertTrue("monthly_share" in c)
            # __getitem__ works with both original and sanitized names
            self.assertIsNotNone(c["monthly share %"])
            self.assertIsNotNone(c["monthly_share"])
            with self.assertRaises(AttributeError):
                _ = c.nonexistent_column_name
            self.assertEqual(len(list(c)), len(sample_cols))
            html = c._repr_html_()
            self.assertIn("c.ตำบล", html)
            self.assertIn("monthly share %", html)

            if hasattr(pl, "LazyFrame") and not added_stub:
                lf = pl.DataFrame({"x": [1], "ยอดรวม": [2]}).lazy()
                cl = etl.cols(lf)
                self.assertIn("x", dir(cl))
                self.assertIn("ยอดรวม", dir(cl))
        finally:
            if added_stub:
                sys.modules.pop("polars", None)


if __name__ == "__main__":
    unittest.main()
