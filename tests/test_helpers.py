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
                "โคเนื้อ (ตัว)",
                "ไก่พื้นเมือง %",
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
            # Direct attribute access for Thai Sara Am (ำ) which Python NFKC-normalizes in identifiers (PEP 3131)
            self.assertIsNotNone(c.ตำบล)
            # Thai combining vowels/tone marks must be preserved when sanitizing spaces/punctuation
            self.assertIn("โคเนื้อ_ตัว", dir(c))
            self.assertIn("ไก่พื้นเมือง", dir(c))
            self.assertIsNotNone(c.โคเนื้อ_ตัว)
            self.assertIsNotNone(c.ไก่พื้นเมือง)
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


    def test_read_csv_encoded_streaming_cp874(self):
        try:
            importlib.import_module("polars")
        except ImportError:
            self.skipTest("polars not installed in host python")

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = pathlib.Path(tmp) / "thai_cp874.csv"
            csv_path.write_bytes("ตำบล,โคเนื้อ\r\nดอนยายหนู,12\r\nกุยบุรี,18\r\n".encode("cp874"))
            df = etl.read_csv_encoded(csv_path, encoding="cp874", chunk_size=16)
            self.assertEqual(df.columns, ["ตำบล", "โคเนื้อ"])
            self.assertEqual(df.height, 2)
            self.assertEqual(df["ตำบล"].to_list(), ["ดอนยายหนู", "กุยบุรี"])

    def test_plot_map_offline_and_max_points_cap(self):
        try:
            import polars as pl
        except ImportError:
            self.skipTest("polars not installed in host python")

        import warnings

        df = pl.DataFrame(
            {
                "LAT": [12.1 + i * 0.001 for i in range(10)],
                "LONG": [99.9 + i * 0.001 for i in range(10)],
            }
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            mv = etl.plot_map(df, offline_basemap=True, max_points=4)
        self.assertEqual(len(mv.payload["points"]), 4)
        self.assertEqual(mv.payload["config"]["total_points"], 10)
        self.assertTrue(mv.payload["config"]["offline_basemap"])
        self.assertTrue(any("max_points=4" in str(w.message) for w in caught))
        html = mv.to_html()
        self.assertIn("startOffline", html)

    def test_plot_epicurve_fills_zero_case_periods(self):
        try:
            import polars as pl
            importlib.import_module("altair")
            importlib.import_module("pandas")
        except ImportError:
            self.skipTest("polars/altair/pandas not installed in host python")

        # Gap of 2 missing days (Jan 02, Jan 03) must be filled with 0-case bars
        df = pl.DataFrame({"onset": ["2026-01-01", "2026-01-01", "2026-01-04"]})
        chart = etl.plot_epicurve(df, date_col="onset", freq="D", fill_zeros=True)
        spec = chart.to_dict()
        datasets = list(spec.get("datasets", {}).values())
        self.assertTrue(datasets)
        rows = datasets[0]
        by_day = {r["__period__"]: r["จำนวนเคส"] for r in rows}
        self.assertEqual(
            by_day,
            {"2026-01-01": 2, "2026-01-02": 0, "2026-01-03": 0, "2026-01-04": 1},
        )


if __name__ == "__main__":
    unittest.main()
