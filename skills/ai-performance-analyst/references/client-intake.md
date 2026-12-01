# Client-specific analysis settings (fill sample fields per engagement)

- Account alias:
- Objective / primary conversion:
- Qualified conversion definition (if available):
- Currency and VAT treatment:
- Reporting timezone:
- Attribution window and conversion lag:
- Source platforms and exported level:
- Date range (up to 30 days):
- Target CPA (optional):
- Target ROAS (optional):
- Known changes / experiments:
- Missing dates: no activity or incomplete export?
- Desired report language:
- Data retention and deletion date (agreed with client):
- Client decision owner:

Run configuration:
```sh
python3 scripts/analyze.py anonymous.csv --out reports/client-alias --currency USD --target-cpa 40 --window 7
```
Replace the example currency and target with the client's values; omit unknown flags. Use the same settings and conversion definition for a like-for-like future review.
