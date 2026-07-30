# TinyFlux Performance Tests

This directory contains comprehensive performance benchmarking tools for TinyFlux.

## Quick Start

Install dependencies and run benchmarks:

```bash
pip install -r requirements.txt
python benchmark.py
```

## Generate Performance Charts

Create detailed visualization charts from benchmark results:

```bash
pip install matplotlib numpy  # Additional dependencies for charts
python benchmark.py           # Generate performance_results.json
python visualize_performance.py
```

This generates three professional charts:
- `charts/write_performance_scaling.png` - Write throughput across database sizes
- `charts/read_performance_scaling.png` - Query performance degradation analysis  
- `charts/performance_analysis.png` - Key insights and performance ratios

## System Requirements

**Hardware:**
- ~100MB available RAM for 100K point benchmarks
- Multi-core CPU recommended for faster processing

**Software:**
- Python 3.9+ 
- Dependencies: `psutil`, `matplotlib`, `numpy`

**Time:**
- ~2-3 minutes total benchmark time (varies by system)
- Progress logging shows real-time status and completion estimates

## Benchmark Details

### Write Performance Testing
- **Database sizes**: 10K, 50K, 100K points
- **Individual Inserts**: Single `.insert()` calls (skipped for 100K+ points)
- **Batch Inserts**: `.insert_multiple()` with batch_size=1000
- **Storage types**: Memory vs CSV file storage

### Read Performance Testing  
- **Query types**: Point lookups, range queries, field filters, complex queries
- **Scaling analysis**: Performance degradation with database size
- **Storage comparison**: Memory vs CSV scan performance

### Index Performance Testing
- **Memory usage**: Linear scaling analysis
- **Rebuild time**: Index reconstruction performance
- **Coverage verification**: 100% index coverage validation

### Field Query Fast-Path Benchmark

`benchmark_high_selectivity.py` isolates field-query (`FieldQuery`)
performance across selectivity levels — queries matching ~1%, 5%, 50%,
and 90% of the rows — for both Memory and CSV storage. It targets the
binary-search fast path in `Index._search_field_fast_path`, which is most
beneficial for low-selectivity queries and converges to roughly
break-even at high selectivity (see `comparison.txt` for why).

```bash
python benchmark_high_selectivity.py
```

This writes `performance_results_high_selectivity.json` (system info,
timestamp, and per-size/per-query `time_ms`/`qps`/`selectivity_pct`
for both storage types). `comparison.txt` documents a before/after run
of this script across a change to the field-query search path, with the
speedup ratios per selectivity level and the caveats behind the
high-selectivity numbers.

## Customization

Modify benchmark parameters in the script:

```python
# Custom benchmark with different sizes
results = run_full_benchmark(
    write_db_sizes=[5000, 25000],      # Custom write test sizes
    query_db_sizes=[10000, 50000]     # Custom query test sizes
)
```

## Output Files

The benchmark generates:
- **Console output**: Real-time progress with timestamps and percentages
- **performance_results.json**: Detailed benchmark data with system info
- **PNG charts**: Professional visualizations in `charts/` directory (when using visualization script)
- **Summary tables**: Key performance metrics and insights
