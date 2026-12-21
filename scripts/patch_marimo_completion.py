#!/usr/bin/env python3
r"""Patch Marimo's completion backend & frontend inside the portable runtime.

Solves 4 major UX limitations in stock Marimo when using Pyrefly LSP + Data/Polars/Thai:
  1. Hybrid LSP + Live Kernel completion in CodeMirror (`cells-*.js`):
     Stock Marimo disables kernel completion whenever an LSP (pyrefly) is enabled.
     This patch merges Pyrefly (fast static types/imports) with live kernel completion
     in parallel, deduplicating by label and boosting live runtime attributes.
  2. Instant DataFrame column completion (`complete.py`):
     Runs BEFORE Jedi (< 2 ms) for `df["`, `df['`, `pl.col("`, `df.select("`,
     `df.filter("`, `df.group_by("`, `df.sort("`, `etl.plot_map(df, ...="`, etc.,
     supporting Polars DataFrame/LazyFrame, Pandas/GeoPandas, ColumnNamespace, and dicts,
     with inline dtype display and partial-prefix filtering.
  3. Fast runtime-first dot completion (`complete.py`):
     Instant < 1 ms path for `etl.cols(df)` (`c.ตำบล`) and live `jedi.Interpreter`-first
     lookup for variables already in `glbls` (e.g. `mo.sql(...)` results, `df.`, `gdf.`).
  4. Full Unicode/Thai identifier support in CodeMirror (`[\p{L}\p{M}\p{N}_]`):
     Fixes Thai combining vowels/tone marks (`ตำบล`, `โคเนื้อ`) in completion matching,
     prefix replacement, and client-side `validFor` filtering.

Idempotent: safe to run multiple times on the same runtime directory.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys

PY_PATCH_MARKER = "# === MARIMO_PORTABLE_SMART_COMPLETION_V2 ==="
JS_PATCH_MARKER = "/*MARIMO_PORTABLE_SMART_COMPLETION_V2*/"


SMART_COMPLETE_PY_BLOCK = f'''

{PY_PATCH_MARKER}
import pathlib as _mp_pathlib
import unicodedata as _mp_unicodedata

_MP_FILE_IO_CALL_RE = re.compile(
    r"\\b(?P<fn>read_csv|scan_csv|read_csv_batched|read_csv_encoded|write_csv|to_csv|"
    r"read_excel|write_excel|to_excel|load_workbook|"
    r"read_parquet|scan_parquet|write_parquet|to_parquet|read_table|write_table|"
    r"read_json|read_ndjson|scan_ndjson|write_json|write_ndjson|to_json|"
    r"read_ipc|scan_ipc|write_ipc|read_feather|read_avro|read_fwf|read_pickle|"
    r"read_stata|read_sas|read_spss|read_html|read_file|to_file|"
    r"save_html|savefig|load|loadtxt|genfromtxt|save|savetxt|"
    r"open|Path|PurePath|WindowsPath|PosixPath|connect)\\s*\\(\\s*(?:\\[\\s*(?:[^\\]\\n]*,\\s*)?)?$"
)
_MP_FILE_KWARG_RE = re.compile(
    r"\\b(?:source|path|file|filename|filepath|filepath_or_buffer|io|output|out|dest|target|database|db)\\s*=\\s*$"
)
_MP_PATH_DIV_RE = re.compile(r"(?:notebook_dir\\s*\\(\\s*\\)|\\bPath\\s*\\([^)\\n]*\\)|[A-Za-z_][A-Za-z0-9_]*)\\s*/\\s*$")
_MP_IGNORED_FS_DIRS = frozenset({{
    "marimo-portable-data",
    ".git",
    "__pycache__",
    "__marimo__",
    ".venv",
    "venv",
    "node_modules",
    ".pytest_cache",
    ".ruff_cache",
}})
_MP_EXT_HINTS: dict[str, tuple[str, ...]] = {{
    "read_csv": (".csv", ".tsv", ".txt", ".gz"),
    "scan_csv": (".csv", ".tsv", ".txt", ".gz"),
    "read_csv_batched": (".csv", ".tsv", ".txt"),
    "read_csv_encoded": (".csv", ".tsv", ".txt"),
    "write_csv": (".csv", ".tsv"),
    "to_csv": (".csv", ".tsv"),
    "read_excel": (".xlsx", ".xls", ".xlsb", ".ods"),
    "write_excel": (".xlsx",),
    "to_excel": (".xlsx",),
    "load_workbook": (".xlsx", ".xlsm"),
    "read_parquet": (".parquet", ".pq"),
    "scan_parquet": (".parquet", ".pq"),
    "write_parquet": (".parquet", ".pq"),
    "to_parquet": (".parquet", ".pq"),
    "read_table": (".parquet", ".pq", ".csv", ".tsv"),
    "write_table": (".parquet", ".pq"),
    "read_json": (".json", ".geojson"),
    "read_ndjson": (".ndjson", ".jsonl", ".json"),
    "scan_ndjson": (".ndjson", ".jsonl", ".json"),
    "read_ipc": (".ipc", ".arrow", ".feather"),
    "scan_ipc": (".ipc", ".arrow", ".feather"),
    "read_feather": (".feather", ".arrow", ".ipc"),
    "read_file": (".gpkg", ".geojson", ".shp", ".kml", ".fgb", ".zip", ".parquet"),
    "to_file": (".gpkg", ".geojson", ".shp", ".fgb"),
    "connect": (".duckdb", ".db", ".sqlite", ".sqlite3"),
    "read_pickle": (".pkl", ".pickle"),
    "read_stata": (".dta",),
    "read_sas": (".sas7bdat", ".xpt"),
    "read_spss": (".sav", ".zsav"),
}}
_MP_GENERIC_DATA_EXTS = frozenset({{
    ".csv", ".tsv", ".xlsx", ".xls", ".xlsb", ".parquet", ".pq",
    ".json", ".jsonl", ".ndjson", ".geojson", ".gpkg", ".shp",
    ".feather", ".arrow", ".ipc", ".duckdb", ".db", ".sqlite", ".txt",
}})

_MP_COL_METHOD_RE = re.compile(
    r"\\.(?:select|filter|group_by|groupby|sort|sort_values|drop|with_columns|"
    r"pivot|unpivot|unique|partition_by|rename|cast|join|explode|fill_null|"
    r"drop_nulls|sum|mean|min|max|median|std|var|count|agg)\\s*\\([^)\\n]*$"
)
_MP_PL_COL_RE = re.compile(
    r"(?:\\b[A-Za-z_][A-Za-z0-9_]*\\s*\\.\\s*)?\\bcol\\s*\\(\\s*\\[?\\s*(?:[^)\\n]*,\\s*)?$"
)
_MP_HELPER_COL_RE = re.compile(
    r"\\b(?:plot_map|plot_chart|plot_epicurve|to_geodf)\\s*\\(\\s*([^\\s,()]+)\\b[^)\\n]*$"
)
_MP_CHAIN_DF_RE = re.compile(
    r"\\b([A-Za-z_][A-Za-z0-9_]*)\\s*\\.\\s*(?:filter|select|with_columns|group_by|groupby|"
    r"sort|sort_values|drop|agg|pivot|unpivot|unique|partition_by|join|rename|cast)\\s*\\("
)


def _mp_is_ident_char(ch: str) -> bool:
    if ch == "_" or ch.isalnum():
        return True
    cat = _mp_unicodedata.category(ch)
    return cat in ("Mn", "Mc")


def _mp_extract_dot_target(document: str) -> tuple[str, str] | None:
    """If document ends with `<root>.<prefix>` (Unicode/Thai safe), return (root, prefix)."""
    last_line = document.splitlines()[-1] if document else ""
    i = len(last_line)
    while i > 0 and _mp_is_ident_char(last_line[i - 1]):
        i -= 1
    prefix = last_line[i:]
    j = i
    while j > 0 and last_line[j - 1] in (" ", "\\t"):
        j -= 1
    if j == 0 or last_line[j - 1] != ".":
        return None
    dot_pos = j - 1
    k = dot_pos
    while k > 0 and last_line[k - 1] in (" ", "\\t"):
        k -= 1
    end_root = k
    while k > 0 and _mp_is_ident_char(last_line[k - 1]):
        k -= 1
    root = last_line[k:end_root]
    if not root or (k > 0 and last_line[k - 1] == "."):
        return None
    return root, prefix


def _mp_extract_root_before_dot_chain(document: str) -> str | None:
    """Best-effort root variable name for any trailing `root.a.b.` expression."""
    last_line = document.splitlines()[-1] if document else ""
    i = len(last_line)
    while i > 0 and (_mp_is_ident_char(last_line[i - 1]) or last_line[i - 1] == "."):
        i -= 1
    expr = last_line[i:]
    if "." not in expr:
        return None
    root = expr.split(".", 1)[0]
    return root if root and root.isidentifier() else None


def _mp_extract_open_quote(line: str) -> tuple[str, str, str] | None:
    """If `line` ends inside an unclosed single-line string literal, return (before_quote, quote, prefix)."""
    in_quote: str | None = None
    quote_pos = -1
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_quote is None:
            if ch == "#":
                return None
            if ch in ("'", '"'):
                # Skip triple quotes
                if line[i : i + 3] == ch * 3:
                    end_tri = line.find(ch * 3, i + 3)
                    if end_tri == -1:
                        return None
                    i = end_tri + 3
                    continue
                in_quote = ch
                quote_pos = i
        else:
            if ch == "\\\\":
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
                quote_pos = -1
        i += 1
    if in_quote is None:
        return None
    return line[:quote_pos], in_quote, line[quote_pos + 1 :]


def _mp_isinstance_external(obj: Any, class_ref: str) -> bool:
    """Safe isinstance check without importing heavy libs (fixes Marimo's bug on Polars 2.x)."""
    parts = class_ref.split(".")
    mod = sys.modules.get(parts[0])
    if mod is None:
        return False
    target: Any = mod
    for part in parts[1:]:
        target = getattr(target, part, None)
        if target is None:
            return False
    return isinstance(obj, target)


def _mp_get_df_columns_with_dtypes(obj: Any) -> list[tuple[str, str]] | None:
    """Return [(col_name, dtype_str), ...] for Polars/LazyFrame/Pandas/GeoPandas/ColumnNamespace."""
    # etl_helpers.ColumnNamespace
    if hasattr(obj, "_columns") and hasattr(obj, "_dtypes") and hasattr(obj, "_mapping"):
        try:
            dtypes = obj._dtypes
            return [(str(c), str(dtypes.get(c, "col"))) for c in obj._columns]
        except Exception:
            return None
    if _mp_isinstance_external(obj, "polars.DataFrame"):
        try:
            return [(str(c), str(dt)) for c, dt in zip(obj.columns, obj.dtypes)]
        except Exception:
            return None
    if _mp_isinstance_external(obj, "polars.LazyFrame"):
        try:
            schema = obj.collect_schema()
            return [(str(c), str(dt)) for c, dt in zip(schema.names(), schema.dtypes())]
        except Exception:
            return None
    if _mp_isinstance_external(obj, "pandas.DataFrame"):
        try:
            dtypes = obj.dtypes
            return [(str(c), str(dtypes[c])) for c in obj.columns]
        except Exception:
            return None
    return None


def _mp_get_obj_keys_with_info(obj: Any, label: str) -> list[tuple[str, str]]:
    df_cols = _mp_get_df_columns_with_dtypes(obj)
    if df_cols is not None:
        return [(col, f"{{dt}} ({{label}})" if dt else label) for col, dt in df_cols]
    if getattr(obj, "_ipython_key_completions_", False):
        try:
            return [(str(k), label) for k in obj._ipython_key_completions_()]
        except Exception:
            return []
    if isinstance(obj, Mapping):
        out: list[tuple[str, str]] = []
        for idx, (k, v) in enumerate(obj.items()):
            if idx >= 200:
                break
            if isinstance(k, str):
                out.append((k, f"{{type(v).__name__}} ({{label}})"))
        return out
    return []


def _mp_fast_key_or_column_completions(
    document: str,
    glbls: dict[str, Any],
    glbls_lock: threading.RLock,
) -> tuple[int, list[CompletionOption]] | None:
    """Instant (< 2 ms) column/key completion without running Jedi."""
    last_line = document.splitlines()[-1] if document else ""
    q = _mp_extract_open_quote(last_line)
    if q is None:
        return None
    before_quote, _quote, prefix = q
    stripped_before = before_quote.rstrip()

    if not glbls_lock.acquire(blocking=False):
        return None
    try:
        items: list[tuple[str, str]] = []

        # Case 1: Bracket indexing `df["...` or `df[["a", "...` or `d["a"]["...`
        if stripped_before.endswith("[") or re.search(r"\\[[^\\]\\n]*,\\s*$", before_quote):
            # Find root var before the bracket chain (supports ASCII & Thai variable names)
            m = re.search(
                r"([^\\s(\\[,=+*/\\-:;.{{}}]+)((?:\\s*\\[\\s*(?:\\"[^\\"\\n]*\\"|'[^'\\n]*')\\s*\\])*)\\s*\\[[^\\]\\n]*$",
                before_quote,
            )
            if m:
                root_name = m.group(1)
                chain_str = m.group(2)
                obj = glbls.get(root_name)
                if obj is not None:
                    ok = True
                    if chain_str:
                        for key_tok in re.findall(r"\\[\\s*(\\"[^\\"\\n]*\\"|'[^'\\n]*')\\s*\\]", chain_str):
                            try:
                                k = ast.literal_eval(key_tok)
                                obj = obj[k]
                            except Exception:
                                ok = False
                                break
                    if ok:
                        items = _mp_get_obj_keys_with_info(obj, root_name)

        # Case 2: `pl.col("...` / `col("...`
        if not items and _MP_PL_COL_RE.search(before_quote):
            seen: set[str] = set()
            # Prefer DataFrame variable referenced on the current statement/last 5 lines
            tail_window = "\\n".join(document.splitlines()[-5:])
            preferred_dfs: list[str] = []
            for m in _MP_CHAIN_DF_RE.finditer(tail_window):
                vname = m.group(1)
                if vname in glbls and vname not in preferred_dfs:
                    preferred_dfs.append(vname)
            preferred_dfs.reverse()

            ordered_names = list(preferred_dfs) + [
                k for k in glbls.keys() if not k.startswith("_") and k not in preferred_dfs
            ]
            for vname in ordered_names:
                cols = _mp_get_df_columns_with_dtypes(glbls.get(vname))
                if not cols:
                    continue
                for col, dt in cols:
                    if col not in seen:
                        seen.add(col)
                        items.append((col, f"{{dt}} ({{vname}})"))
                # If we matched a specific chained DataFrame (e.g. `df.filter(pl.col("`),
                # keep only that DataFrame's columns so suggestions stay laser-focused.
                if vname in preferred_dfs and items:
                    break

        # Case 3: DataFrame method with string column arg `df.select("...`, `df.group_by("...`
        if not items and _MP_COL_METHOD_RE.search(before_quote):
            m_df = re.search(
                r"([A-Za-z_][A-Za-z0-9_]*)\\s*\\.(?:select|filter|group_by|groupby|sort|sort_values|"
                r"drop|with_columns|pivot|unpivot|unique|partition_by|rename|cast|join|explode|"
                r"fill_null|drop_nulls|sum|mean|min|max|median|std|var|count|agg)\\s*\\([^)\\n]*$",
                before_quote,
            )
            if m_df:
                root_name = m_df.group(1)
                obj = glbls.get(root_name)
                if obj is not None:
                    items = _mp_get_obj_keys_with_info(obj, root_name)

        # Case 4: `etl.plot_map(df, lat_col="...` / `plot_chart(df, x="...` / `plot_epicurve(df, ...`
        if not items:
            m_h = _MP_HELPER_COL_RE.search(before_quote)
            if m_h:
                root_name = m_h.group(1)
                obj = glbls.get(root_name)
                if obj is not None:
                    items = _mp_get_obj_keys_with_info(obj, root_name)

        if not items:
            return None

        # Sort prefix matches first if user already typed part of the column name
        if prefix:
            plower = prefix.lower()
            starts = [it for it in items if it[0].lower().startswith(plower)]
            contains = [
                it
                for it in items
                if plower in it[0].lower() and not it[0].lower().startswith(plower)
            ]
            # Keep non-matching out only if we have matches; otherwise return all for fuzzy UI
            if starts or contains:
                items = starts + contains

        options = [
            CompletionOption(name=col, type="column", completion_info=info)
            for col, info in items
        ]
        return len(prefix), options
    finally:
        glbls_lock.release()


def _mp_fast_column_namespace_dot(
    document: str,
    glbls: dict[str, Any],
    glbls_lock: threading.RLock,
) -> tuple[int, list[CompletionOption]] | None:
    """Instant (< 1 ms) dot completion for `etl.cols(df)` (`c.ตำบล`, `c.โคเนื้อ`)."""
    target = _mp_extract_dot_target(document)
    if target is None:
        return None
    root_name, prefix = target
    if not glbls_lock.acquire(blocking=False):
        return None
    try:
        obj = glbls.get(root_name)
        if obj is None or not (
            hasattr(obj, "_mapping") and hasattr(obj, "_dtypes") and hasattr(obj, "_columns")
        ):
            return None
        mapping = obj._mapping
        dtypes = obj._dtypes
        plower = prefix.lower()
        options: list[CompletionOption] = []
        for attr, orig in mapping.items():
            if plower and plower not in attr.lower() and plower not in orig.lower():
                continue
            dt = str(dtypes.get(orig, "Expr"))
            info = dt if attr == orig else f"{{dt}} · {{orig}}"
            options.append(CompletionOption(name=attr, type="col_attr", completion_info=info))
        if not options and prefix:
            for attr, orig in mapping.items():
                dt = str(dtypes.get(orig, "Expr"))
                info = dt if attr == orig else f"{{dt}} · {{orig}}"
                options.append(CompletionOption(name=attr, type="col_attr", completion_info=info))
        return len(prefix), options
    finally:
        glbls_lock.release()


_mp_orig_get_completions = _get_completions


def _get_completions(
    codes: list[str],
    document: str,
    glbls: dict[str, Any],
    glbls_lock: threading.RLock,
) -> tuple[jedi.Script, list[jedi.api.classes.Completion]]:
    # Live-first for dot access on variables already present in `glbls`
    # (10-50x faster than static `jedi.Script`, and works on `mo.sql(...)` results & live DataFrames!)
    root = _mp_extract_root_before_dot_chain(document)
    if root and root in glbls:
        try:
            script, completions = _get_completions_with_interpreter(document, glbls, glbls_lock)
            if completions:
                return script, completions
            try:
                glbls_lock.release()
            except Exception:
                pass
        except Exception as e:
            LOGGER.debug("Live-first interpreter completion failed: %s", e)
            try:
                glbls_lock.release()
            except Exception:
                pass
    return _mp_orig_get_completions(codes, document, glbls, glbls_lock)


def _mp_format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{{num_bytes}} B"
    if num_bytes < 1024 * 1024:
        return f"{{num_bytes / 1024:.0f}} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{{num_bytes / (1024 * 1024):.1f}} MB"
    return f"{{num_bytes / (1024 * 1024 * 1024):.2f}} GB"


def _mp_notebook_base_dir(use_notebook_dir: bool) -> _mp_pathlib.Path:
    if use_notebook_dir:
        try:
            from marimo._runtime.context import get_context

            fn = getattr(get_context(), "filename", None)
            if fn:
                p = _mp_pathlib.Path(fn).resolve().parent
                if p.is_dir():
                    return p
        except Exception:
            pass
    return _mp_pathlib.Path(os.getcwd())


def _mp_fast_file_path_completions(document: str) -> tuple[int, list[CompletionOption]] | None:
    """Instant (< 5 ms) file-path completion inside read_csv/read_excel/read_parquet/open/Path/etc."""
    last_line = document.splitlines()[-1] if document else ""
    q = _mp_extract_open_quote(last_line)
    if q is None:
        return None
    before_quote, _quote, prefix = q

    fn_name: str | None = None
    use_nb_dir = False

    m_fn = _MP_FILE_IO_CALL_RE.search(before_quote)
    if m_fn:
        fn_name = m_fn.group("fn")
    elif _MP_FILE_KWARG_RE.search(before_quote):
        # Also detect enclosing call name for extension ranking if present
        m_encl = re.search(r"\\b(read_\\w+|scan_\\w+|write_\\w+|to_\\w+|open|Path|connect)\\s*\\(", before_quote)
        fn_name = m_encl.group(1) if m_encl else ""
    elif _MP_PATH_DIV_RE.search(before_quote):
        use_nb_dir = "notebook_dir" in before_quote
        fn_name = ""
    elif prefix.startswith(("./", "../", ".\\\\", "..\\\\")) or ("/" in prefix and not prefix.startswith(("http://", "https://"))):
        fn_name = ""
    else:
        return None

    # Split typed prefix into (parent_dir_part, leaf_prefix) supporting forward/backslash
    norm_prefix = prefix.replace("\\\\", "/")
    if "/" in norm_prefix:
        parent_part, leaf_prefix = norm_prefix.rsplit("/", 1)
    else:
        parent_part, leaf_prefix = "", norm_prefix

    base_dir = _mp_notebook_base_dir(use_nb_dir)
    if parent_part:
        # Handle absolute paths (e.g. "D:/data/") or relative subdirs ("./sub", "../data")
        cand_parent = _mp_pathlib.Path(parent_part + ("/" if parent_part.endswith(":") else ""))
        scan_dir = cand_parent if cand_parent.is_absolute() else (base_dir / parent_part)
    else:
        scan_dir = base_dir

    try:
        if not scan_dir.is_dir():
            return None
        raw_entries = list(os.scandir(scan_dir))
    except OSError:
        return None

    preferred_exts = _MP_EXT_HINTS.get(fn_name or "", ())
    leaf_lower = leaf_prefix.lower()
    show_hidden = leaf_prefix.startswith(".")

    matched_files: list[tuple[str, str]] = []
    dirs_list: list[tuple[str, str]] = []
    other_files: list[tuple[str, str]] = []

    for entry in raw_entries:
        name = entry.name
        if not show_hidden and (name.startswith(".") or name in _MP_IGNORED_FS_DIRS):
            continue
        if leaf_lower and leaf_lower not in name.lower():
            continue
        try:
            is_dir = entry.is_dir()
        except OSError:
            continue
        if is_dir:
            dirs_list.append((name + "/", "folder"))
        else:
            try:
                sz = _mp_format_size(entry.stat().st_size)
            except OSError:
                sz = "file"
            ext = _mp_pathlib.Path(name).suffix.lower()
            if (preferred_exts and ext in preferred_exts) or (not preferred_exts and ext in _MP_GENERIC_DATA_EXTS):
                matched_files.append((name, sz))
            else:
                other_files.append((name, sz))

    # Sort each bucket: prefix matches first, then alphabetical
    def _sort_key(item: tuple[str, str]) -> tuple[int, str]:
        nl = item[0].lower()
        starts = 0 if (not leaf_lower or nl.startswith(leaf_lower)) else 1
        return (starts, nl)

    matched_files.sort(key=_sort_key)
    dirs_list.sort(key=_sort_key)
    other_files.sort(key=_sort_key)

    options: list[CompletionOption] = []
    for name, info in matched_files[:80]:
        options.append(CompletionOption(name=name, type="file_match", completion_info=info))
    for name, info in dirs_list[:50]:
        options.append(CompletionOption(name=name, type="file_dir", completion_info=info))
    for name, info in other_files[:80]:
        options.append(CompletionOption(name=name, type="file_path", completion_info=info))

    if not options:
        return None
    return len(leaf_prefix), options


_mp_orig_complete = complete


def complete(
    request: CodeCompletionCommand,
    graph: dataflow.DirectedGraph,
    glbls: dict[str, Any],
    glbls_lock: threading.RLock,
    stream: Stream,
    docstrings_limit: int = 35,
    timeout: float | None = None,
) -> None:
    if not request.document.strip():
        _write_no_completions(stream, request.id)
        return

    # Fast-path 0: Instant working-folder file-path completion (`pl.read_csv("`, `read_excel("`, `open("`, ...)
    try:
        fp_res = _mp_fast_file_path_completions(request.document)
        if fp_res is not None:
            prefix_len, options = fp_res
            _write_completion_result(
                stream=stream,
                completion_id=request.id,
                prefix_length=prefix_len,
                options=options,
            )
            return
    except Exception as e:
        LOGGER.debug("Fast file-path completion failed: %s", e)

    # Fast-path 1: Instant DataFrame / LazyFrame / dict column & key completions
    try:
        col_res = _mp_fast_key_or_column_completions(request.document, glbls, glbls_lock)
        if col_res is not None:
            prefix_len, options = col_res
            _write_completion_result(
                stream=stream,
                completion_id=request.id,
                prefix_length=prefix_len,
                options=options,
            )
            return
    except Exception as e:
        LOGGER.debug("Fast column completion failed: %s", e)

    # Fast-path 2: Instant dot completions for etl_helpers.ColumnNamespace (`c.`)
    try:
        ns_res = _mp_fast_column_namespace_dot(request.document, glbls, glbls_lock)
        if ns_res is not None:
            prefix_len, options = ns_res
            _write_completion_result(
                stream=stream,
                completion_id=request.id,
                prefix_length=prefix_len,
                options=options,
            )
            return
    except Exception as e:
        LOGGER.debug("Fast ColumnNamespace completion failed: %s", e)

    effective_timeout = timeout if timeout is not None else 0.7
    _mp_orig_complete(
        request=request,
        graph=graph,
        glbls=glbls,
        glbls_lock=glbls_lock,
        stream=stream,
        docstrings_limit=docstrings_limit,
        timeout=effective_timeout,
    )
'''


def find_site_packages(python_dir: pathlib.Path) -> pathlib.Path:
    win_sp = python_dir / "Lib" / "site-packages"
    if win_sp.is_dir():
        return win_sp
    unix_lib = python_dir / "lib"
    if unix_lib.is_dir():
        for child in sorted(unix_lib.iterdir()):
            sp = child / "site-packages"
            if child.is_dir() and child.name.startswith("python") and sp.is_dir():
                return sp
    raise RuntimeError(f"Could not locate site-packages under {python_dir}")


def patch_complete_py(site_packages: pathlib.Path) -> None:
    target = site_packages / "marimo" / "_runtime" / "complete.py"
    if not target.is_file():
        raise RuntimeError(f"Missing Marimo completion file: {target}")

    text = target.read_text(encoding="utf-8")
    if PY_PATCH_MARKER in text:
        print(f"[patch_marimo_completion] complete.py already patched: {target}")
        return

    # Upgrade cleanly if an earlier MARIMO_PORTABLE_SMART_COMPLETION_V* block was already appended
    prev_idx = text.find("# === MARIMO_PORTABLE_SMART_COMPLETION_V")
    if prev_idx != -1:
        text = text[:prev_idx]

    # Sanity check that the functions we wrap exist
    for sym in ("def _get_completions(", "def complete(", "def _isinstance_external("):
        if sym not in text:
            raise RuntimeError(f"Expected `{sym}` in {target}; Marimo version may have changed")

    patched = text.rstrip() + "\n" + SMART_COMPLETE_PY_BLOCK.lstrip("\n")
    # Compile-check before writing
    compile(patched, str(target), "exec")
    target.write_text(patched, encoding="utf-8", newline="\n")
    print(f"[patch_marimo_completion] Patched backend: {target}")


def patch_frontend_cells_js(site_packages: pathlib.Path, python_dir: pathlib.Path) -> None:
    assets_dir = site_packages / "marimo" / "_static" / "assets"
    candidates = sorted(assets_dir.glob("cells-*.js"))
    if not candidates:
        raise RuntimeError(f"No cells-*.js bundle found in {assets_dir}")

    target = candidates[0]
    text = target.read_text(encoding="utf-8")
    if JS_PATCH_MARKER in text:
        print(f"[patch_marimo_completion] Frontend already patched: {target.name}")
        return

    # 1) Patch Sp.asCompletionResult: support inline column dtypes (`column`/`col_attr`) & Unicode validFor
    pat_as_comp = re.compile(
        r"asCompletionResult\((?P<p>\w+),(?P<m>\w+)\)\{"
        r"return\{from:(?P=p)-(?P=m)\.prefix_length,"
        r"options:(?P=m)\.options\.map\((?P<o>\w+)=>\(\{label:(?P=o)\.name,type:(?P=o)\.type,"
        r"boost:(?P<boost>\w+)\[(?P=o)\.type\]\?\?1,info:\(\)=>(?P<info>\w+)\((?P=o)\.completion_info\)\}\)\),"
        r"validFor:/\^\\w\*\$/\}\}"
    )
    m1 = pat_as_comp.search(text)
    if not m1:
        raise RuntimeError(f"Anchor 1 (asCompletionResult) not found in {target.name}")
    p, m, o, boost, info = m1.group("p", "m", "o", "boost", "info")
    rep1 = (
        f"asCompletionResult({p},{m}){{"
        f"let _t0={m}.options.length>0?{m}.options[0].type:``;"
        f"let _isCol=_t0===`column`;"
        f"let _isFile=_t0===`file_match`||_t0===`file_dir`||_t0===`file_path`;"
        f"return{{from:{p}-{m}.prefix_length,"
        f"options:{m}.options.map({o}=>{{let _k={o}.type;"
        f"if(_k===`column`||_k===`col_attr`)return{{label:{o}.name,type:`property`,detail:{o}.completion_info||void 0,boost:10}};"
        f"if(_k===`file_match`||_k===`file_dir`||_k===`file_path`)return{{label:{o}.name,type:_k===`file_dir`?`namespace`:`text`,detail:{o}.completion_info||void 0,boost:_k===`file_match`?14:_k===`file_dir`?10:6}};"
        f"return{{label:{o}.name,type:_k,boost:{boost}[_k]??1,info:()=>({info}({o}.completion_info))}}}}),"
        f"validFor:_isFile?/^[^\"'\\\\/\\n]*$/:_isCol?/^[^\"'\\n]*$/:/^[\\p{{L}}\\p{{M}}\\p{{N}}_]*$/u}}}}"
    )
    text = text[: m1.start()] + rep1 + text[m1.end() :]

    # 2) Patch LSP requestCompletion: Unicode/Thai token matching & validFor
    pat_req = re.compile(
        r"=(?P<l>\w+)\?(?P<e>\w+)\.matchBefore\((?P=l)\)\?\?(?P=e)\.matchBefore\(/\[a-zA-Z0-9_\]\+/\)"
        r":(?P=e)\.matchBefore\(/\[a-zA-Z0-9_\]\+/\)"
    )
    m2 = pat_req.search(text)
    if not m2:
        raise RuntimeError(f"Anchor 2 (requestCompletion matchBefore) not found in {target.name}")
    l_var, e_var = m2.group("l", "e")
    rep2 = (
        f"={l_var}?{e_var}.matchBefore({l_var})??{e_var}.matchBefore(/[\\p{{L}}\\p{{M}}\\p{{N}}_]+/u)"
        f":{e_var}.matchBefore(/[\\p{{L}}\\p{{M}}\\p{{N}}_]+/u)"
    )
    text = text[: m2.start()] + rep2 + text[m2.end() :]

    # Patch validFor inside requestCompletion (immediately after rep2)
    req_window_start = m2.start()
    req_window = text[req_window_start : req_window_start + 700]
    if "validFor:/^\\w*$/" not in req_window:
        raise RuntimeError(f"Anchor 2b (requestCompletion validFor) not found in {target.name}")
    req_window_new = req_window.replace("validFor:/^\\w*$/", "validFor:/^[\\p{L}\\p{M}\\p{N}_]*$/u", 1)
    text = text[:req_window_start] + req_window_new + text[req_window_start + 700 :]

    # 3) Patch Qb's LSP override to merge LSP + live kernel (`hybridKernelSource`) cleanly & without duplicates
    pat_qb_override = re.compile(
        r"override:\[async (?P<ctx>\w+)=>\{let (?P<plg>\w+)=(?P=ctx)\.view\?(?P<getp>\w+)\((?P=ctx)\.view\):null;"
        r"if\((?P=plg)==null\)return null;"
        r"let\{state:(?P<st>\w+),pos:(?P<pos>\w+)\}=(?P=ctx),"
        r"(?P<trg>\w+)=(?P<trfn>[\w$]+)\((?P=ctx),(?P=plg)\.client\.capabilities\?\.completionProvider\?\.triggerCharacters\?\?\[\],(?P<cfg>\w+)\.completionMatchBefore\);"
        r"return (?P=trg)==null\?null:await (?P=plg)\.requestCompletion\((?P=ctx),(?P<posfn>[\w$]+)\((?P=st)\.doc,(?P=pos)\),(?P=trg)\)\},"
        r"\.\.\.(?P=cfg)\.completionConfig\?\.override\|\|\[\]\]"
    )
    m3 = pat_qb_override.search(text)
    if not m3:
        raise RuntimeError(f"Anchor 3 (Qb LSP override) not found in {target.name}")
    ctx, plg, getp, st, pos, trg, trfn, cfg, posfn = m3.group(
        "ctx", "plg", "getp", "st", "pos", "trg", "trfn", "cfg", "posfn"
    )
    str_kernel_trigger_js = (
        r'''(?:\[\s*(?:[^\]\n]*,\s*)?|\b(?:col|select|filter|group_by|groupby|sort|sort_values|drop|with_columns|pivot|unpivot|unique|partition_by|rename|cast|join|explode|fill_null|drop_nulls|plot_map|plot_chart|plot_epicurve|to_geodf|read_csv|scan_csv|read_csv_batched|read_csv_encoded|write_csv|to_csv|read_excel|write_excel|to_excel|load_workbook|read_parquet|scan_parquet|write_parquet|to_parquet|read_table|write_table|read_json|read_ndjson|scan_ndjson|write_json|write_ndjson|to_json|read_ipc|scan_ipc|write_ipc|read_feather|read_avro|read_fwf|read_pickle|read_stata|read_sas|read_spss|read_html|read_file|to_file|save_html|savefig|load|loadtxt|genfromtxt|save|savetxt|open|Path|PurePath|WindowsPath|PosixPath|connect)\s*\([^)\n]*|\b(?:source|path|file|filename|filepath|filepath_or_buffer|io|output|out|dest|target|database|db)\s*=\s*|\/\s*)["'][^"'\n]*|["'](?:\.\.?\/|[^"'\n]*\/[^"'\n]*)'''
    )
    is_col_re_js = f"/(?:{str_kernel_trigger_js})$/u"
    rep3 = (
        f"override:[async {ctx}=>{{"
        f"let _k={cfg}.completionConfig?.hybridKernelSource;"
        f"let _bef={ctx}.state.doc.sliceString(Math.max(0,{ctx}.pos-240),{ctx}.pos);"
        f"let _isCol={is_col_re_js}.test(_bef);"
        f"if(_isCol&&_k){{try{{return await _k({ctx})}}catch{{return null}}}}"
        f"let _lspP=(async()=>{{let {plg}={ctx}.view?{getp}({ctx}.view):null;if({plg}==null)return null;"
        f"let{{state:{st},pos:{pos}}}={ctx},"
        f"{trg}={trfn}({ctx},{plg}.client.capabilities?.completionProvider?.triggerCharacters??[],{cfg}.completionMatchBefore);"
        f"return {trg}==null?null:await {plg}.requestCompletion({ctx},{posfn}({st}.doc,{pos}),{trg})}})();"
        f"let _wantK=Boolean(_k)&&({ctx}.explicit||/\\.\\s*[\\p{{L}}\\p{{M}}\\p{{N}}_]*$/u.test(_bef)||/[\\u0E00-\\u0E7F][\\p{{L}}\\p{{M}}\\p{{N}}_]*$/u.test(_bef));"
        f"if(!_wantK)return await _lspP;"
        f"let _kP=Promise.resolve().then(()=>_k({ctx})).catch(()=>null);"
        f"let _lRes=await _lspP;"
        f"let _kRes=_lRes?await Promise.race([_kP,new Promise(_r=>setTimeout(()=>_r(null),280))]):await _kP;"
        f"if(!_lRes)return _kRes;"
        f"if(!_kRes||!_kRes.options?.length)return _lRes;"
        f"let _map=new Map();"
        f"for(let _o of (_lRes.options||[])){{if(_o&&_o.label&&!_map.has(_o.label))_map.set(_o.label,_o)}}"
        f"for(let _o of _kRes.options){{if(!_o||!_o.label)continue;"
        f"if(!_map.has(_o.label)){{_map.set(_o.label,{{..._o,boost:(_o.boost??1)+4}})}}"
        f"else{{let _ex=_map.get(_o.label);if(!_ex.info&&_o.info)_map.set(_o.label,{{..._ex,info:_o.info}})}}}}"
        f"let _from=_lRes.from;if(typeof _kRes.from===`number`&&_kRes.from<_from)_from=_kRes.from;"
        f"return{{..._lRes,from:_from,options:Array.from(_map.values()),validFor:/^[\\p{{L}}\\p{{M}}\\p{{N}}_]*$/u}}"
        f"}},...{cfg}.completionConfig?.override||[]]"
    )
    text = text[: m3.start()] + rep3 + text[m3.end() :]

    # 4) Patch Python language getExtension: pass hybridKernelSource: fC and Unicode + column completionMatchBefore
    orig_sig_on = re.escape(r"/(\w+|\w+\.|\/)$/")
    orig_sig_off = re.escape(r"/(\w+|\w+\.|\(|\/|,)$/")
    pat_get_ext = re.compile(
        r"let (?P<s>\w+)=(?P<t>\w+)\.signature_hint_on_typing,"
        r"(?P<c>\w+)=(?P=s)\?" + orig_sig_on + r":" + orig_sig_off + r";"
        r"if\((?P<o>\w+)\.length>0\)\{(?P<body1>.{0,700}?)completionConfig:(?P<r>\w+),diagnosticsEnabled:"
        r"(?P<body2>.{0,700}?)return\[\$r\(\{\.\.\.(?P=r),override:\[(?P<kfn>\w+)\]\}\)",
        re.DOTALL,
    )
    m4 = pat_get_ext.search(text)
    if not m4:
        raise RuntimeError(f"Anchor 4 (getExtension completionConfig) not found in {target.name}")
    s_v, t_v, c_v, o_v, body1, r_v, body2, kfn = m4.group(
        "s", "t", "c", "o", "body1", "r", "body2", "kfn"
    )
    match_sig_on = (
        f"/(?:[\\p{{L}}\\p{{M}}\\p{{N}}_]+|[\\p{{L}}\\p{{M}}\\p{{N}}_]+\\.|\\/|{str_kernel_trigger_js})$/u"
    )
    match_sig_off = (
        f"/(?:[\\p{{L}}\\p{{M}}\\p{{N}}_]+|[\\p{{L}}\\p{{M}}\\p{{N}}_]+\\.|\\(|\\/|,|{str_kernel_trigger_js})$/u"
    )
    rep4 = (
        f"let {s_v}={t_v}.signature_hint_on_typing,"
        f"{c_v}={s_v}?{match_sig_on}:{match_sig_off};"
        f"if({o_v}.length>0){{{body1}completionConfig:{{...{r_v},hybridKernelSource:{kfn}}},diagnosticsEnabled:"
        f"{body2}return[$r({{...{r_v},override:[{kfn}]}})"
    )
    text = text[: m4.start()] + rep4 + text[m4.end() :]

    # Prepend marker comment
    text = JS_PATCH_MARKER + "\n" + text
    target.write_text(text, encoding="utf-8", newline="\n")

    # Syntax-verify the patched ES module JS bundle with bundled Node.js (`--input-type=module --check`)!
    node_candidates = [
        site_packages / "nodejs_wheel" / "node.exe",
        site_packages / "nodejs_wheel" / "bin" / "node",
    ]
    node_bin = next((str(p) for p in node_candidates if p.is_file()), None) or shutil.which("node")
    if node_bin:
        proc = subprocess.run(
            [node_bin, "--input-type=module", "--check"],
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Patched JS failed `node --input-type=module --check`: {proc.stderr}")
        print(f"[patch_marimo_completion] Patched & syntax-verified frontend: {target.name}")
    else:
        print(f"[patch_marimo_completion] Patched frontend (node not found for --check): {target.name}")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <python_dir>", file=sys.stderr)
        return 2
    python_dir = pathlib.Path(sys.argv[1]).resolve()
    site_packages = find_site_packages(python_dir)
    patch_complete_py(site_packages)
    patch_frontend_cells_js(site_packages, python_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
