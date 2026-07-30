"""High-selectivity field query benchmark for the Index fast path.

Complements `benchmark.py` by isolating field-query performance across a
range of result selectivities (1%, 5%, 50%, 90% of the database). The
Index's binary-search fast path (`Index._search_field_fast_path`) prunes
the sorted-value cache instead of testing every stored value, which is
most beneficial at low selectivity (few matches, most of the scan is
skipped) and least beneficial at high selectivity (nearly the whole
sorted array must be walked and materialized into the result set
anyway). Run this script before and after a change to the field-query
path to see how the speedup varies with selectivity; see
`comparison.txt` for a worked before/after comparison and caveats.
"""

import json
import os
import random
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from benchmark import generate_time_series_data, get_system_info

from tinyflux import FieldQuery, TinyFlux
from tinyflux.storages import CSVStorage, MemoryStorage

DB_SIZES = [10_000, 50_000, 100_000]


def benchmark_high_selectivity(
    storage_type: str, db_sizes: List[int]
) -> Dict[str, Dict[str, Any]]:
    """Run field queries of varying selectivity across database sizes.

    For each size in `db_sizes`, builds a fresh database of randomly
    generated time series points (see `generate_time_series_data`) and
    times four `FieldQuery().value >= x` queries whose thresholds are
    chosen so that they match roughly 1%, 5%, 50%, and 90% of the
    points, respectively (`value` is uniform over 0-99, so `>= 99`
    matches ~1%, `>= 95` ~5%, `>= 50` ~50%, `>= 10` ~90%).

    Args:
        storage_type: Either "Memory" or "CSV" (case-insensitive);
            selects the TinyFlux storage backend under test.
        db_sizes: Database sizes (point counts) to benchmark.

    Returns:
        Mapping of `"{db_size:,}"` to a mapping of query name
        (`field_filter_{1,5,50,90}pct`) to timing/result stats
        (`time_ms`, `qps`, `results_count`, `selectivity_pct`).
    """
    print(
        f"\n🎯 High-Selectivity Field Query Benchmark - {storage_type} Storage"
    )

    results = {}

    for db_size in db_sizes:
        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"\n [{timestamp}] Testing queries with {db_size:,} points...")

        if storage_type.lower() == "memory":
            db = TinyFlux(storage=MemoryStorage)
            csv_path = None
        else:
            temp_file = tempfile.NamedTemporaryFile(
                mode="w", suffix=".csv", delete=False
            )
            csv_path = temp_file.name
            temp_file.close()
            db = TinyFlux(csv_path, storage=CSVStorage)

        try:
            start_time = datetime.now(timezone.utc) - timedelta(days=7)
            test_points = generate_time_series_data(db_size, start_time)
            db.insert_multiple(test_points, batch_size=5000)

            query_types = {
                "field_filter_1pct": lambda: db.search(
                    FieldQuery().value >= 99
                ),
                "field_filter_5pct": lambda: db.search(
                    FieldQuery().value >= 95
                ),
                "field_filter_50pct": lambda: db.search(
                    FieldQuery().value >= 50
                ),
                "field_filter_90pct": lambda: db.search(
                    FieldQuery().value >= 10
                ),
            }

            size_results = {}

            for query_name, query_func in query_types.items():
                for _ in range(3):
                    query_func()

                start_time = time.time()
                results_list = query_func()
                end_time = time.time()

                query_time_ms = (end_time - start_time) * 1000
                qps = (
                    1000 / query_time_ms if query_time_ms > 0 else float("inf")
                )

                size_results[query_name] = {
                    "time_ms": round(query_time_ms, 1),
                    "qps": int(qps) if qps != float("inf") else 999999,
                    "results_count": len(results_list),
                    "selectivity_pct": round(
                        100 * len(results_list) / db_size, 1
                    ),
                }

                print(
                    f"    🔍 {query_name}: {qps:.0f} qps "
                    f"({query_time_ms:.1f}ms, "
                    f"{size_results[query_name]['selectivity_pct']}% "
                    f"of {db_size:,} matched)"
                )

            results[f"{db_size:,}"] = size_results
        finally:
            if csv_path and os.path.exists(csv_path):
                try:
                    os.unlink(csv_path)
                except Exception:
                    pass

    return results


def main() -> None:
    """Run the high-selectivity benchmark across storage types."""
    random.seed(42)

    all_results: Dict[str, Any] = {
        "system_info": get_system_info(),
        "timestamp": datetime.now().isoformat(),
        "memory_storage": benchmark_high_selectivity("Memory", DB_SIZES),
        "csv_storage": benchmark_high_selectivity("CSV", DB_SIZES),
    }

    output_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "performance_results_high_selectivity.json",
    )
    with open(output_path, "w") as f:
        json.dump(all_results, f, indent=2)

    print(f"\n✅ Results written to {output_path}")


if __name__ == "__main__":
    main()
