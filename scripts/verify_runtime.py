#!/usr/bin/env python3
"""Comprehensive post-prune verification for the embedded Python runtime.

Runs every bundled library, CLI tool, LSP bridge check, helper unit test,
and real Marimo HTML export to guarantee Round-2 pruning broke nothing.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile


def check_cli(name: str, args: list[str], env: dict[str, str]) -> str:
    exe = shutil.which(name, path=env.get("PATH"))
    assert exe, f"{name} binary missing on PATH"
    out = subprocess.check_output([exe, *args], text=True, env=env).strip()
    return out


def main() -> int:
    root_dir = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None

    # 1) Core & scientific imports + functional exercises
    import altair as alt
    import duckdb
    import epiweeks
    import etl_helpers as etl
    import fastexcel
    import geopandas as gpd
    import jedi
    import marimo
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import networkx as nx
    import numpy as np
    import openpyxl
    import pandas as pd
    import pip
    import polars as pl
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pyproj
    import scipy.stats as stats
    import shapely.geometry as geom
    import sklearn.linear_model as sk_lm
    import sqlglot
    import statsmodels.api as sm
    import truststore
    import xlsxwriter

    # Polars + DuckDB + PyArrow roundtrip
    df = pl.DataFrame({"a": [1, 2, 3], "b": [10.0, 20.0, 30.0], "ตำบล": ["ก", "ข", "ค"]})
    con = duckdb.connect()
    res = con.execute("SELECT SUM(a) FROM df").fetchone()
    assert res == (6,), f"unexpected duckdb result: {res}"
    tbl = df.to_arrow()
    assert isinstance(tbl, pa.Table) and tbl.num_rows == 3

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)

        # Parquet via PyArrow
        pq_path = tmp_path / "t.parquet"
        pq.write_table(tbl, pq_path)
        assert pq.read_table(pq_path).num_rows == 3

        # Excel write/read (openpyxl, xlsxwriter, fastexcel)
        xlsx_path = tmp_path / "t.xlsx"
        df.write_excel(xlsx_path)
        wb = openpyxl.load_workbook(xlsx_path)
        assert wb.active.max_row == 4
        wb.close()
        fe_wb = fastexcel.read_excel(xlsx_path)
        assert len(fe_wb.sheet_names) >= 1

        # GeoPandas + PyProj + Shapely + Pyogrio (write/read GeoPackage)
        gdf = gpd.GeoDataFrame(
            {"id": [1, 2]},
            geometry=[geom.Point(99.93, 12.14), geom.Point(99.85, 12.07)],
            crs="EPSG:4326",
        )
        gdf_utm = gdf.to_crs("EPSG:32647")
        assert gdf_utm.crs.to_epsg() == 32647
        gpkg = tmp_path / "t.gpkg"
        gdf.to_file(gpkg, driver="GPKG")
        assert len(gpd.read_file(gpkg)) == 2

        # Matplotlib Agg PNG render
        fig, ax = plt.subplots()
        ax.plot([1, 2, 3], [1, 4, 9])
        png_path = tmp_path / "t.png"
        fig.savefig(png_path)
        plt.close(fig)
        assert png_path.stat().st_size > 100

        # Altair chart spec
        chart_dict = alt.Chart(pd.DataFrame({"x": [1, 2], "y": [3, 4]})).mark_bar().encode(x="x", y="y").to_dict()
        assert "mark" in chart_dict

        # SciPy, scikit-learn, statsmodels, epiweeks, networkx, sqlglot
        assert stats.fisher_exact([[10, 2], [1, 12]]).pvalue < 0.05
        model = sk_lm.LinearRegression().fit(np.array([[1], [2], [3]]), np.array([2, 4, 6]))
        assert abs(model.coef_[0] - 2.0) < 1e-6
        ols_res = sm.OLS([2, 4, 6], sm.add_constant([1, 2, 3])).fit()
        assert abs(ols_res.params[1] - 2.0) < 1e-6
        assert epiweeks.Week(2026, 1).week == 1
        g = nx.path_graph(4)
        assert nx.shortest_path_length(g, 0, 3) == 3
        assert "SELECT" in sqlglot.transpile("select 1", read="duckdb")[0].upper()

        # Jedi autocomplete check (verifies .pyi stubs were preserved)
        jedi_names = [c.name for c in jedi.Script("import polars as pl\npl.DataFr").complete(2, 9)]
        assert "DataFrame" in jedi_names, f"jedi completion failed: {jedi_names}"

        # etl_helpers functional checks (cols, epi_2x2, offline MapView)
        c = etl.cols(df)
        assert "ตำบล" in dir(c) and "a" in dir(c)
        assert etl.epi_2x2(20, 30, 5, 45).height >= 6
        mv = etl.plot_map(
            pl.DataFrame({"LAT": [12.14], "LONG": [99.93], "name": ["A"]}),
            lat_col="LAT",
            lon_col="LONG",
        )
        assert "leaflet" in mv.to_html().lower()

        # Marimo LSP bridge (index.cjs + pyrefly + node) check
        from marimo._server.lsp import PyreflyServer

        marimo_root = pathlib.Path(marimo.__file__).resolve().parent
        lsp_index = marimo_root / "_lsp" / "index.cjs"
        assert lsp_index.is_file(), f"missing marimo LSP bridge: {lsp_index}"
        srv = PyreflyServer(port=0)
        req_ok = srv.validate_requirements()
        assert req_ok is True, f"PyreflyServer requirements failed: {req_ok}"
        assert srv.get_command()[0] == "node"

        # Smart Hybrid Completion patch verification (backend + frontend marker)
        import json
        import threading
        import time
        from marimo._runtime import complete as mo_complete
        from marimo._runtime import dataflow as mo_dataflow
        from marimo._runtime.commands import CodeCompletionCommand

        class _CaptureStream:
            def __init__(self) -> None:
                self.messages: list[object] = []

            def write(self, data) -> None:
                self.messages.append(data)

        def _run_complete(doc: str, glbls_map: dict):
            stream = _CaptureStream()
            graph = mo_dataflow.DirectedGraph()
            lock = threading.RLock()
            req = CodeCompletionCommand(id="req1", document=doc, cell_id="cell_cur")
            t0 = time.monotonic()
            mo_complete.complete(req, graph, glbls_map, lock, stream)
            ms = (time.monotonic() - t0) * 1000.0
            assert stream.messages, f"no completion message for {doc!r}"
            msg = stream.messages[-1]
            if isinstance(msg, (bytes, bytearray)):
                msg = json.loads(msg.decode("utf-8"))
            elif isinstance(msg, str):
                msg = json.loads(msg)
            if isinstance(msg, dict):
                opts = msg.get("options", [])
                plen = msg.get("prefix_length", 0)
                names = [o["name"] if isinstance(o, dict) else o.name for o in opts]
                infos = [o.get("completion_info") if isinstance(o, dict) else o.completion_info for o in opts]
            else:
                opts = getattr(msg, "options", [])
                plen = getattr(msg, "prefix_length", 0)
                names = [o["name"] if isinstance(o, dict) else o.name for o in opts]
                infos = [o.get("completion_info") if isinstance(o, dict) else o.completion_info for o in opts]
            return plen, names, infos, ms

        df_thai = pl.DataFrame({"ตำบล": ["ก", "ข"], "โคเนื้อ": [5, 10], "farm_id": [1, 2]})
        lf_thai = df_thai.lazy()
        c_ns = etl.cols(df_thai)
        live_glbls = {
            "pl": pl,
            "etl": etl,
            "df": df_thai,
            "lf": lf_thai,
            "summary_sql": df_thai,
            "c": c_ns,
        }

        # 1) pl.col(" and Thai partial prefix pl.col("ตำ
        plen, names, infos, ms = _run_complete('df.filter(pl.col("', live_glbls)
        assert plen == 0 and "ตำบล" in names and "โคเนื้อ" in names, f"pl.col failed: {names}"
        assert any("Int64" in (i or "") for i in infos), f"dtype missing in info: {infos}"
        assert ms < 150, f"pl.col completion too slow: {ms:.1f}ms"

        plen, names, _, _ = _run_complete('pl.col("ตำ', live_glbls)
        assert plen == 2 and names[0] == "ตำบล", f"Thai prefix pl.col failed: plen={plen}, {names}"

        # 2) df["โค, df.select(", lf.group_by(", etl.plot_map(df, color_col="
        plen, names, _, _ = _run_complete('df["โค', live_glbls)
        assert plen == 2 and names[0] == "โคเนื้อ", f"df[' prefix failed: plen={plen}, {names}"

        plen, names, _, _ = _run_complete('df.select("', live_glbls)
        assert "farm_id" in names and "ตำบล" in names, f"df.select failed: {names}"

        plen, names, _, _ = _run_complete('lf.group_by("', live_glbls)
        assert "ตำบล" in names and "โคเนื้อ" in names, f"LazyFrame group_by failed: {names}"

        plen, names, _, _ = _run_complete('etl.plot_map(df, color_col="', live_glbls)
        assert "ตำบล" in names, f"etl.plot_map column completion failed: {names}"

        # 3) Instant etl.cols(df) dot completion (`c.` and `c.ตำ`)
        plen, names, _, ms = _run_complete("c.", live_glbls)
        assert plen == 0 and "ตำบล" in names and "โคเนื้อ" in names, f"c. failed: {names}"
        assert ms < 150, f"c. completion too slow: {ms:.1f}ms"

        plen, names, _, _ = _run_complete("c.ตำ", live_glbls)
        assert plen == 2 and names[0] == "ตำบล", f"c.ตำ failed: plen={plen}, {names}"

        # 4) Live runtime mo.sql DataFrame methods (`summary_sql.fil`) & Expr methods (`c.โคเนื้อ.su`)
        plen, names, _, _ = _run_complete("summary_sql.fil", live_glbls)
        assert "filter" in names, f"summary_sql live method failed: {names}"

        plen, names, _, _ = _run_complete("c.โคเนื้อ.su", live_glbls)
        assert "sum" in names, f"c.โคเนื้อ Expr method failed: {names}"

        # 5) Instant file-path completion (`pl.read_csv("`, `read_excel("`, `read_parquet("`, `open("`, subdirs)
        fp_dir = tmp_path / "fp_workspace"
        (fp_dir / "data").mkdir(parents=True)
        (fp_dir / "marimo-portable-data").mkdir(parents=True)
        (fp_dir / "farm_survey_messy.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        (fp_dir / "report.xlsx").write_bytes(b"PK\x03\x04")
        (fp_dir / "events.parquet").write_bytes(b"PAR1")
        (fp_dir / "notes.txt").write_text("hello", encoding="utf-8")
        (fp_dir / "data" / "sub_survey.csv").write_text("x\n1\n", encoding="utf-8")
        (fp_dir / "marimo-portable-data" / "internal.csv").write_text("x\n", encoding="utf-8")

        old_cwd = os.getcwd()
        try:
            os.chdir(fp_dir)
            plen, names, infos, ms = _run_complete('pl.read_csv("', live_glbls)
            assert plen == 0 and names[0] == "farm_survey_messy.csv", f"read_csv file completion failed: {names}"
            assert "report.xlsx" in names and "events.parquet" in names and "data/" in names, f"missing other files: {names}"
            assert "marimo-portable-data/" not in names, f"internal cache dir leaked: {names}"
            assert ms < 150, f"file-path completion too slow: {ms:.1f}ms"

            plen, names, _, _ = _run_complete('pl.read_csv("farm', live_glbls)
            assert plen == 4 and names[0] == "farm_survey_messy.csv", f"read_csv prefix failed: plen={plen}, {names}"

            plen, names, _, _ = _run_complete('pl.read_excel("', live_glbls)
            assert plen == 0 and names[0] == "report.xlsx", f"read_excel ranking failed: {names}"

            plen, names, _, _ = _run_complete('pl.read_parquet("', live_glbls)
            assert plen == 0 and names[0] == "events.parquet", f"read_parquet ranking failed: {names}"

            plen, names, _, _ = _run_complete('pl.read_csv("data/', live_glbls)
            assert plen == 0 and "sub_survey.csv" in names, f"subdir completion failed: {names}"

            plen, names, _, _ = _run_complete('pl.read_csv("data/sub', live_glbls)
            assert plen == 3 and names[0] == "sub_survey.csv", f"subdir prefix failed: plen={plen}, {names}"

            plen, names, _, _ = _run_complete('open("', live_glbls)
            assert "farm_survey_messy.csv" in names and "notes.txt" in names, f"open() failed: {names}"

            plen, names, _, _ = _run_complete('mo.notebook_dir() / "', live_glbls)
            assert "farm_survey_messy.csv" in names, f"notebook_dir() / failed: {names}"

            # Non-path second kwarg must NOT spam file paths
            fp_nonpath = mo_complete._mp_fast_file_path_completions('pl.read_csv("farm_survey_messy.csv", separator="')
            assert fp_nonpath is None, f"unexpected file completion in separator=: {fp_nonpath}"
        finally:
            os.chdir(old_cwd)

        # 6) Frontend JS hybrid patch marker present
        cells_bundles = list((marimo_root / "_static" / "assets").glob("cells-*.js"))
        assert cells_bundles, "cells-*.js bundle missing"
        assert "MARIMO_PORTABLE_SMART_COMPLETION_V2" in cells_bundles[0].read_text(encoding="utf-8")

        # Marimo CLI export HTML smoke test (if repo root provided)
        sub_env = os.environ.copy()
        sub_env["PYTHONDONTWRITEBYTECODE"] = "1"
        sub_env["DO_NOT_TRACK"] = "1"
        sub_env["MARIMO_NO_TELEMETRY"] = "1"
        sub_env["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
        sub_env["XDG_CACHE_HOME"] = str(tmp_path / "cache")
        sub_env["XDG_STATE_HOME"] = str(tmp_path / "state")
        sub_env["MPLCONFIGDIR"] = str(tmp_path / "mpl")

        if root_dir is not None:
            starter = root_dir / "examples" / "starter_etl.py"
            if starter.is_file():
                # Copy into tmp_path so marimo does not create examples/__marimo__/ in the repo
                starter_copy = tmp_path / "starter_etl.py"
                shutil.copy2(starter, starter_copy)
                html_out = tmp_path / "starter.html"
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        "-m",
                        "marimo",
                        "export",
                        "html",
                        str(starter_copy),
                        "-o",
                        str(html_out),
                    ],
                    env=sub_env,
                    capture_output=True,
                    text=True,
                )
                if proc.returncode != 0:
                    raise RuntimeError(
                        f"marimo export html failed (exit {proc.returncode}):\n"
                        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
                    )
                assert html_out.is_file() and html_out.stat().st_size > 1000

            tests_dir = root_dir / "tests"
            if tests_dir.is_dir():
                subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        "-m",
                        "unittest",
                        "discover",
                        "-s",
                        str(tests_dir),
                        "-v",
                    ],
                    check=True,
                    env=sub_env,
                )

        # 2) External tool binaries on PATH
        nv = check_cli("node", ["--version"], sub_env)
        pfv = check_cli("pyrefly", ["--version"], sub_env)
        rv = check_cli("ruff", ["--version"], sub_env)
        uvv = check_cli("uv", ["--version"], sub_env)

    # Keep truststore & pip verified
    assert hasattr(truststore, "inject_into_ssl")
    assert pip.__version__
    assert pyproj.__version__
    assert xlsxwriter.__version__

    print(
        f"Verified Marimo: {marimo.__version__} | Polars: {pl.__version__} | "
        f"DuckDB: {duckdb.__version__} | Node: {nv} | {pfv} | {rv} | {uvv}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
