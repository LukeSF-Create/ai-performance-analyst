---
name: ai-performance-analyst
description: Read-only analysis of aggregated paid media exports.
---
# Workflow
Confirm the conversion definition, currency, date coverage, attribution maturity and target. Use the generic CSV schema. Run scripts/analyze.py and inspect its warnings. Explain weighted changes, separate observations from hypotheses, and suggest actions for human review. Use explicit equal windows and do not infer a pause from missing or zero delivery. Use scripts/history.py for chronological comparisons; never score a forecast using data unavailable at decision time. No ad account actions.
