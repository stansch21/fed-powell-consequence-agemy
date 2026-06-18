# fed-powell-consequence-agemy

## UNH daily historical P/E

This repository includes a small, dependency-free Python script that builds UnitedHealth Group (NYSE: UNH) daily historical trailing P/E from 2022 through the latest available trading day.

```bash
python3 scripts/unh_daily_pe.py --start 2022-01-01 --output data/unh_daily_pe.csv
```

If your environment blocks direct downloads, save the source files locally and pass them explicitly:

```bash
python3 scripts/unh_daily_pe.py \
  --prices-csv path/to/unh_stooq.csv \
  --facts-json path/to/sec_companyfacts_CIK0000731766.json \
  --output data/unh_daily_pe.csv
```

The output CSV contains:

- `date`: trading date.
- `close`: Stooq daily close for `UNH.US`.
- `volume`: daily volume.
- `ttm_diluted_eps`: trailing-twelve-month diluted EPS calculated from SEC `EarningsPerShareDiluted` facts.
- `pe_ttm`: `close / ttm_diluted_eps`.
- `eps_source`: the SEC filings used for the TTM EPS value.

The calculation forward-fills each new TTM EPS value from its SEC filing date, so the daily P/E uses only EPS information that was available on that date.
