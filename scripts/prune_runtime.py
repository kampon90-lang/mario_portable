#!/usr/bin/env python3
"""Round-2 safe runtime pruner shared by scripts/setup_runtime.ps1 and .sh.

Removes non-runtime bloat (test suites, Tcl/Tk leftovers, Copilot LSP assets,
npm/corepack inside nodejs_wheel, C/Cython build sources, static/import libs,
and bytecode caches) while preserving:
  - pip, uv, truststore (for online package installation into user_site)
  - node + marimo/_lsp/index.cjs + pyrefly + ruff + jedi (for Marimo LSP & formatting)
  - *.pyi type stubs (used by pyrefly & jedi for autocomplete/diagnostics)
  - *.dist-info metadata (used by importlib.metadata, marimo, pip, uv)
  - runtime testing helpers (numpy/testing, pandas/_testing, matplotlib/testing)
"""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys

STDLIB_PRUNE_DIRS = (
    "test",
    "tests",
    "tkinter",
    "idlelib",
    "turtledemo",
    "ensurepip",
)

# Relative paths under site-packages that are safe to remove completely
SITE_PACKAGES_EXACT_PRUNE_DIRS = (
    # GitHub Copilot LSP bundle (~82 MB: 6-platform rg/.node binaries + 15 tree-sitter WASMs).
    # Marimo's Pyrefly/Ruff/Jedi LSP uses marimo/_lsp/index.cjs + node, NOT copilot/.
    ("marimo", "_lsp", "copilot"),
    # npm & corepack (~14 MB, ~2,200 files) — Marimo only needs the `node` binary itself
    ("nodejs_wheel", "lib", "node_modules"),
    ("nodejs_wheel", "include"),
    # C/C++ SDK headers for building extensions against Arrow/NumPy
    ("pyarrow", "include"),
    ("numpy", "_core", "include"),
    ("numpy", "core", "include"),
    # Sample data / docs / benchmarks
    ("matplotlib", "mpl-data", "sample_data"),
    ("jsonschema", "benchmarks"),
    ("numpy", "doc"),
)

# Directory names under site-packages that are safe to prune recursively
# (NOT "testing" or "_testing", which numpy/pandas/matplotlib import at runtime)
SITE_PACKAGES_RECURSIVE_PRUNE_DIRS = {"tests", "test", "benchmarks"}

# Subtrees under site-packages where recursive directory/extension pruning must NOT descend
PROTECTED_SITE_PREFIXES = (
    ("pip",),
    ("jedi", "third_party"),
    ("_etl_vendor",),
)

# Build-time-only file extensions under site-packages (never loaded by Python at runtime)
SITE_PACKAGES_PRUNE_EXTS = (
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hpp",
    ".pxd",
    ".pxi",
    ".pyx",
    ".lib",
    ".a",
    ".la",
    ".exp",
    ".def",
    ".pdb",
    ".map",
)

# Top-level python/ directories that are unused after tkinter/man removal
TOP_LEVEL_PRUNE_DIRS = ("tcl", "share")

# npm/corepack/node wrapper scripts in python/Scripts (Windows) or python/bin (Unix).
# Removing the pip `node` wrapper avoids hardcoded build-time shebangs shadowing the real native
# `nodejs_wheel/node.exe` (Windows) or `nodejs_wheel/bin/node` (Unix).
UNUSED_NODE_WRAPPERS = (
    "node",
    "node.exe",
    "npm",
    "npm.exe",
    "npm.cmd",
    "npx",
    "npx.exe",
    "npx.cmd",
    "corepack",
    "corepack.exe",
    "corepack.cmd",
)


def dir_stats(root: pathlib.Path) -> tuple[int, int]:
    total_bytes = 0
    total_files = 0
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                if not os.path.islink(p):
                    total_bytes += os.path.getsize(p)
                total_files += 1
            except OSError:
                pass
    return total_bytes, total_files


def rm_path(path: pathlib.Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except OSError:
            pass


def find_stdlib_and_site_packages(python_dir: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    # Windows layout: python/Lib & python/Lib/site-packages
    win_lib = python_dir / "Lib"
    if (win_lib / "site-packages").is_dir():
        return win_lib, win_lib / "site-packages"

    # Unix layout: python/lib/python3.X & python/lib/python3.X/site-packages
    unix_lib = python_dir / "lib"
    if unix_lib.is_dir():
        for child in sorted(unix_lib.iterdir()):
            if child.is_dir() and child.name.startswith("python") and (child / "site-packages").is_dir():
                return child, child / "site-packages"

    raise RuntimeError(f"Could not locate stdlib/site-packages under {python_dir}")


def is_protected_rel(rel_parts: tuple[str, ...]) -> bool:
    if not rel_parts:
        return False
    # Never alter *.dist-info metadata (importlib.metadata, pip, uv, marimo rely on it)
    if any(part.endswith(".dist-info") for part in rel_parts):
        return True
    for prefix in PROTECTED_SITE_PREFIXES:
        if rel_parts[: len(prefix)] == prefix:
            return True
    return False


def prune_cpython_leftovers(python_dir: pathlib.Path, stdlib_dir: pathlib.Path) -> None:
    for folder in STDLIB_PRUNE_DIRS:
        rm_path(stdlib_dir / folder)

    for top in TOP_LEVEL_PRUNE_DIRS:
        rm_path(python_dir / top)

    # Windows DLLs: Tcl/Tk and CPython internal _test extensions
    dlls_dir = python_dir / "DLLs"
    if dlls_dir.is_dir():
        for p in dlls_dir.iterdir():
            name = p.name.lower()
            if (
                name.startswith(("tcl", "tk", "_tkinter", "_test"))
                or name == "_ctypes_test.pyd"
            ):
                rm_path(p)

    # Unix lib-dynload & lib/ Tcl/Tk leftovers
    dynload_dir = stdlib_dir / "lib-dynload"
    if dynload_dir.is_dir():
        for p in dynload_dir.iterdir():
            name = p.name.lower()
            if name.startswith(("_tkinter", "_test", "_ctypes_test")):
                rm_path(p)

    unix_lib = python_dir / "lib"
    if unix_lib.is_dir():
        for p in unix_lib.iterdir():
            name = p.name.lower()
            if name.startswith(("libtcl", "libtk", "tcl", "tk", "itcl", "tdbc")):
                rm_path(p)

    # Remove npm/npx/corepack wrapper scripts (keep node/node.exe)
    for bin_dir in (python_dir / "Scripts", python_dir / "bin"):
        if bin_dir.is_dir():
            for wrapper in UNUSED_NODE_WRAPPERS:
                rm_path(bin_dir / wrapper)


def prune_site_packages(site_packages: pathlib.Path) -> None:
    # 1) Exact known bloat directories
    for rel in SITE_PACKAGES_EXACT_PRUNE_DIRS:
        rm_path(site_packages.joinpath(*rel))

    # Also remove npm/npx/corepack wrappers inside nodejs_wheel/bin (Unix) — MUST keep real `node` binary!
    node_bin = site_packages / "nodejs_wheel" / "bin"
    if node_bin.is_dir():
        for wrapper in UNUSED_NODE_WRAPPERS:
            if wrapper not in ("node", "node.exe"):
                rm_path(node_bin / wrapper)

    # 2) Recursive walk for test dirs & build-only files
    for root, dirs, files in os.walk(site_packages, topdown=True):
        root_path = pathlib.Path(root)
        rel_parts = root_path.relative_to(site_packages).parts

        if is_protected_rel(rel_parts):
            dirs[:] = []
            continue

        for d in list(dirs):
            child_rel = rel_parts + (d,)
            if is_protected_rel(child_rel):
                dirs.remove(d)
                continue
            if d in SITE_PACKAGES_RECURSIVE_PRUNE_DIRS:
                rm_path(root_path / d)
                dirs.remove(d)

        for f in files:
            if f.lower().endswith(SITE_PACKAGES_PRUNE_EXTS):
                rm_path(root_path / f)


def prune_caches_and_debug_files(python_dir: pathlib.Path) -> None:
    for root, dirs, files in os.walk(python_dir, topdown=True):
        root_path = pathlib.Path(root)
        for d in list(dirs):
            if d == "__pycache__":
                rm_path(root_path / d)
                dirs.remove(d)
        for f in files:
            fl = f.lower()
            if fl.endswith((".pyc", ".pyo", ".pdb")) or (
                os.name != "nt" and fl.endswith(".a")
            ):
                rm_path(root_path / f)


def strip_linux_shared_libs(python_dir: pathlib.Path) -> None:
    """Strip debug symbols from .so files on Linux only.

    Skipped on macOS to avoid invalidating Mach-O ad-hoc signatures on Apple Silicon.
    """
    if not sys.platform.startswith("linux"):
        return
    strip_bin = shutil.which("strip")
    if not strip_bin:
        return

    stripped = 0
    for root, _, files in os.walk(python_dir):
        for f in files:
            if f.endswith(".so") or ".so." in f:
                p = os.path.join(root, f)
                if os.path.islink(p):
                    continue
                res = subprocess.run(
                    [strip_bin, "--strip-unneeded", p],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if res.returncode == 0:
                    stripped += 1
    print(f"Stripped debug symbols from {stripped} Linux .so libraries")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <python_dir>", file=sys.stderr)
        return 2

    python_dir = pathlib.Path(sys.argv[1]).resolve()
    if not python_dir.is_dir():
        print(f"Python dir not found: {python_dir}", file=sys.stderr)
        return 1

    before_bytes, before_files = dir_stats(python_dir)
    stdlib_dir, site_packages = find_stdlib_and_site_packages(python_dir)

    prune_cpython_leftovers(python_dir, stdlib_dir)
    prune_site_packages(site_packages)
    prune_caches_and_debug_files(python_dir)
    strip_linux_shared_libs(python_dir)

    after_bytes, after_files = dir_stats(python_dir)
    mb = 1024 * 1024
    saved_mb = (before_bytes - after_bytes) / mb
    print(
        f"Pruned runtime: {before_bytes / mb:.1f} MB ({before_files} files) -> "
        f"{after_bytes / mb:.1f} MB ({after_files} files) | "
        f"saved {saved_mb:.1f} MB and {before_files - after_files} files"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
