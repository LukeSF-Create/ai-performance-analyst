# AI Performance Analyst

A local, read-only campaign analytics toolkit for aggregated CSV exports. It calculates weighted CTR, CPC, CVR, CPA and other metrics, compares reporting windows and produces printable reports. Operating modes support growth, balanced and cost-control priorities. Historical analysis supports weekday comparisons and observational operation-event comparisons.

## Quick start

Python 3.9+; no API key or dependencies required.

```sh
python3 scripts/analyze.py examples/synthetic.csv --out demo-output --currency USD --target-cpa 40 --demo
python3 -m unittest discover -s tests
```

See the schema and fixed-window guide in references. Run `python3 scripts/history.py --help` for historical CSV analysis.

All examples are fictional. No actual customer records, account integrations or confidential information are included. Data stays local. Do not submit confidential data through public issues. Recommendations are not automated actions or guarantees. Historical comparisons are observational and may be affected by confounding and attribution latency.
