#!/usr/bin/env python3
"""Deterministically pack and compress python/ into assets/runtime.tar.zst + .sha256.

Uses zstd level 19 with Long-Distance Matching (window_log=27, i.e. 128 MiB — the
standard ZSTD_WINDOWLOG_LIMIT_DEFAULT supported out-of-the-box by Rust zstd).
Sorting tar entries ensures adjacent packages with duplicate files (e.g., pyogrio
and pyproj's 9.7 MB proj.db) sit close together in the stream for LDM deduplication.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import sys
import tarfile
import time


def iter_sorted_paths(root: pathlib.Path):
    """Yield (full_path, arcname) in deterministic sorted order."""
    yield root, "python"
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        dp = pathlib.Path(dirpath)
        rel_dir = dp.relative_to(root)
        for d in dirnames:
            full = dp / d
            arc = ("python" / rel_dir / d).as_posix()
            yield full, arc
        for f in filenames:
            full = dp / f
            arc = ("python" / rel_dir / f).as_posix()
            yield full, arc


def main() -> int:
    if len(sys.argv) < 5:
        print(
            f"Usage: {sys.argv[0]} <python_dir> <out_zst> <out_hash> <build_tools_dir> [zstd_level]",
            file=sys.stderr,
        )
        return 2

    python_dir = pathlib.Path(sys.argv[1]).resolve()
    out_zst = pathlib.Path(sys.argv[2]).resolve()
    out_hash = pathlib.Path(sys.argv[3]).resolve()
    build_tools_dir = sys.argv[4]
    level = int(sys.argv[5]) if len(sys.argv) >= 6 else int(os.environ.get("ZSTD_LEVEL", "19"))

    sys.path.insert(0, build_tools_dir)
    import zstandard as zstd

    t0 = time.monotonic()
    # window_log=27 (128 MiB) matches libzstd's default decode window limit so Rust zstd decodes without extra config
    params = zstd.ZstdCompressionParameters.from_level(
        level,
        enable_ldm=1,
        window_log=27,
        threads=-1,
    )
    cctx = zstd.ZstdCompressor(compression_params=params)

    print(f"Compressing {python_dir} with zstd level={level}, LDM=on, window_log=27 (multi-threaded)...")
    with open(out_zst, "wb") as raw_fh:
        with cctx.stream_writer(raw_fh) as zst_writer:
            with tarfile.open(mode="w|", fileobj=zst_writer) as tar:
                for full_path, arcname in iter_sorted_paths(python_dir):
                    tar.add(full_path, arcname=arcname, recursive=False)

    h = hashlib.sha256()
    with open(out_zst, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    digest = h.hexdigest()
    out_hash.write_text(digest, encoding="ascii")

    elapsed = time.monotonic() - t0
    size_mb = out_zst.stat().st_size / (1024 * 1024)
    print(f"Created {out_zst} ({size_mb:.1f} MB, SHA-256: {digest[:16]}...) in {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
