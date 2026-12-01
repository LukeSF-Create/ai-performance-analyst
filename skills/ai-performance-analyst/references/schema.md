# Input schema
UTF-8 CSV (UTF-8 BOM accepted). One row per UTC/account-local calendar date and campaign; choose consistent timezone. Required headers: date,campaign,impressions,clicks,spend,conversions. Optional: qualified_conversions,revenue. Dates YYYY-MM-DD. Counts can be fractional only for attributed conversions; nonnegative finite numbers. Campaign names anonymized (do not include customer identifiers). Numeric values must be unformatted (no commas/currency symbols).
- `conversions`: one agreed primary conversion event. Do not sum event types or duplicate attributed counts.
- `qualified_conversions`: a subset of primary conversions measured on a consistent basis; optional. Leave blank if unavailable, zero only if measured zero.
- `revenue`: attributable revenue in the same account currency as spend. Do not mix currencies, VAT treatments, attribution windows, or reporting time zones.
- Include zero-activity rows if possible and document whether omitted rows mean no activity. Gaps are warned and can distort comparisons.
- Different platforms: export and map to this canonical schema, keeping campaigns unique (e.g. platform-prefixed anonymous IDs). Compare only metrics whose definitions agree; do not imply deduplication across platforms.

For v1.4 dimensions, date windows, nullable fields, change logs and CLI examples see [fixed-window CLI](fixed-window-cli.md).
