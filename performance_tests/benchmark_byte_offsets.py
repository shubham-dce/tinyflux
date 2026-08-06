#!/usr/bin/env python3
"""Performance benchmark for the byte-offset table (random-access reads).

This script is deliberately self-contained -- it only imports from the
public `tinyflux` package and the standard library, with no dependency
on anything else in performance_tests/ or on any internal attribute
introduced by the byte-offset table feature itself. That portability
is what lets the exact same script be run, unmodified, against both
the pre-feature baseline and the current codebase (e.g. via separate
virtualenvs / git worktrees) for a true before/after comparison.

What it measures, for CSV-backed databases of increasing size (up to
100,000 points, per the project's benchmark scope):

  1. Cold-open cost: opening an existing, populated CSV file (which
     triggers an automatic reindex on a fresh TinyFlux instance).
     This one is measured as a true single cold call, since it is
     inherently a one-time cost.
  2. get() for a point tagged as the FIRST, MIDDLE, and LAST inserted
     row. This is the core scenario the byte-offset table targets: a
     query whose match sits near the end of a large file should not
     require scanning through almost the entire file to reach it.
  3. search() for a handful of matches scattered across the file
     (first/middle/last together), to show that a batch of matches
     costs roughly the match count, not the file size.
  4. search() matching *every* point -- a path that both the old and
     new code handle via the same full, non-indexed-style scan, used
     here purely as a regression sanity check (this should show no
     meaningful difference between codebases).
  5. Batch insert throughput via insert_multiple(), as a regression
     sanity check on the write path (which now does a small amount of
     extra bookkeeping per row to maintain the offset table).

Measurements 2-4 use one untimed warm-up call followed by the median
of several timed repeats (matching the warm-up convention already
used elsewhere in performance_tests/benchmark.py), since a single
truly-cold call is dominated by one-time interpreter/cache effects
that swamp the underlying algorithmic cost being compared.

Usage:
    python performance_tests/benchmark_byte_offsets.py
    python performance_tests/benchmark_byte_offsets.py --sizes 1000 10000
    python performance_tests/benchmark_byte_offsets.py --json out.json
"""

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import tinyflux as _tinyflux_pkg
from tinyflux import FieldQuery, Point, TagQuery, TinyFlux
from tinyflux.storages import CSVStorage


def _make_points(n: int) -> List[Point]:
    """Build n Points, each addressable by a unique 'row_id' tag.

    Timestamps are monotonically increasing (as they would be for
    real time-series data arriving in order), which keeps the Index
    valid through insertion without needing special-casing here.
    """
    start = datetime(2020, 1, 1, tzinfo=timezone.utc)

    return [
        Point(
            time=start + timedelta(seconds=i),
            measurement="m",
            tags={"row_id": str(i), "sensor": f"s{i % 50}"},
            fields={"value": float(i % 1000)},
        )
        for i in range(n)
    ]


def _time_call(fn, warmup: int = 1, repeats: int = 3) -> float:
    """Time fn, returning the median elapsed seconds over several runs.

    A warm-up call (matching the convention already used elsewhere in
    performance_tests/benchmark.py) is run first and excluded from
    timing, since a single truly-cold call is dominated by one-time
    interpreter/cache effects rather than the algorithm being
    measured. The median of several timed repeats then smooths out
    remaining scheduling jitter.
    """
    for _ in range(warmup):
        fn()

    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append(time.perf_counter() - start)

    samples.sort()
    return samples[len(samples) // 2]


def benchmark_positional_lookups(size: int) -> Dict[str, Any]:
    """Benchmark get()/search() at the start, middle, and end of a file.

    Args:
        size: Number of points to populate the database with.

    Returns:
        A dict of timing and correctness results for this size.
    """
    fd, path = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    os.unlink(path)  # CSVStorage creates the file itself.

    try:
        points = _make_points(size)

        # Write phase: batch insert, then close to force a real,
        # cold reopen for the read measurements below (matching the
        # "open an existing large CSV and query it" scenario the
        # feature targets, not a warm in-process instance).
        write_db = TinyFlux(path, storage=CSVStorage)
        write_start = time.perf_counter()
        write_db.insert_multiple(points, batch_size=5000)
        write_time = time.perf_counter() - write_start
        write_db.close()

        # Cold open: auto_index=True (default) triggers a full
        # reindex() on open, which is also where the byte-offset
        # table gets built (or not, pre-feature).
        open_start = time.perf_counter()
        db = TinyFlux(path, storage=CSVStorage)
        open_time = time.perf_counter() - open_start

        first_id, mid_id, last_id = "0", str(size // 2), str(size - 1)

        # Single-shot get() timings at three positions. Each is
        # measured once (not averaged over a warm loop), since the
        # scenario being measured is precisely "one query landing on
        # a specific row," not steady-state throughput.
        get_first_time = _time_call(
            lambda: db.get(TagQuery().row_id == first_id)
        )
        get_middle_time = _time_call(
            lambda: db.get(TagQuery().row_id == mid_id)
        )
        get_last_time = _time_call(lambda: db.get(TagQuery().row_id == last_id))

        # Correctness check alongside the timing -- a benchmark that
        # silently measured the wrong thing would be worse than none.
        got_first = db.get(TagQuery().row_id == first_id)
        got_middle = db.get(TagQuery().row_id == mid_id)
        got_last = db.get(TagQuery().row_id == last_id)
        correct = (
            got_first is not None
            and got_first.tags["row_id"] == first_id
            and got_middle is not None
            and got_middle.tags["row_id"] == mid_id
            and got_last is not None
            and got_last.tags["row_id"] == last_id
        )

        # A handful of scattered matches in one search() call.
        scattered_query = (
            (TagQuery().row_id == first_id)
            | (TagQuery().row_id == mid_id)
            | (TagQuery().row_id == last_id)
        )
        scattered_time = _time_call(lambda: db.search(scattered_query))

        # Full-file match: exercises the same non-indexed-style scan
        # path in both old and new code (regression sanity check).
        full_scan_time = _time_call(lambda: db.search(FieldQuery().value >= 0))

        db.close()

        return {
            "size": size,
            "write_seconds": round(write_time, 4),
            "writes_per_second": (
                int(size / write_time) if write_time > 0 else None
            ),
            "cold_open_seconds": round(open_time, 4),
            "get_first_ms": round(get_first_time * 1000, 3),
            "get_middle_ms": round(get_middle_time * 1000, 3),
            "get_last_ms": round(get_last_time * 1000, 3),
            "scattered_search_ms": round(scattered_time * 1000, 3),
            "full_scan_search_ms": round(full_scan_time * 1000, 3),
            "correct": correct,
        }
    finally:
        if os.path.exists(path):
            os.unlink(path)


def run(sizes: List[int]) -> Dict[str, Any]:
    """Run the positional-lookup benchmark across several database sizes."""
    print("Byte-offset table performance benchmark")
    print(f"Python {platform.python_version()} on {platform.platform()}")
    print(f"tinyflux package: {os.path.dirname(_tinyflux_pkg.__file__)}")
    print(f"Sizes: {', '.join(f'{s:,}' for s in sizes)}\n")

    results = []

    for size in sizes:
        print(f"--- {size:,} points ---")
        row = benchmark_positional_lookups(size)
        results.append(row)

        print(f"  write:          {row['writes_per_second']:,} points/sec")
        print(f"  cold open:      {row['cold_open_seconds'] * 1000:.2f} ms")
        print(f"  get() first:    {row['get_first_ms']:.3f} ms")
        print(f"  get() middle:   {row['get_middle_ms']:.3f} ms")
        print(f"  get() last:     {row['get_last_ms']:.3f} ms")
        print(f"  scattered x3:   {row['scattered_search_ms']:.3f} ms")
        print(f"  full scan:      {row['full_scan_search_ms']:.3f} ms")
        print(f"  correct:        {row['correct']}\n")

    return {
        "system": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
        },
        "results": results,
    }


def main() -> None:
    """Parse args and run the benchmark."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=[1_000, 10_000, 50_000, 100_000],
        help="Database sizes to test (default: 1000 10000 50000 100000)",
    )
    parser.add_argument(
        "--json",
        type=str,
        default=None,
        help="Optional path to write results as JSON.",
    )
    args = parser.parse_args()

    output = run(args.sizes)

    if args.json:
        with open(args.json, "w") as f:
            json.dump(output, f, indent=2)
        print(f"Results written to {args.json}")

    if not all(r["correct"] for r in output["results"]):
        print("CORRECTNESS FAILURE in at least one size.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()