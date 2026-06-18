#!/usr/bin/env python3
"""Build UnitedHealth Group (UNH) daily historical P/E from 2022 to today.

The script uses:
- Stooq daily OHLCV prices for UNH.US.
- SEC company facts for reported diluted EPS.

Daily P/E is calculated as the daily adjusted close divided by trailing-twelve-month
(TTM) diluted EPS known as of each SEC filing date. This avoids look-ahead bias: a
new EPS value is only used on and after the date the company filed the report.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterable
from urllib.request import Request, urlopen

CIK_UNH = "0000731766"
STOOQ_URL = "https://stooq.com/q/d/l/?s=unh.us&i=d"
SEC_FACTS_URL = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK_UNH}.json"
DEFAULT_USER_AGENT = "fed-powell-consequence-agemy research script contact@example.com"


@dataclass(frozen=True)
class EpsFact:
    fiscal_year: int
    fiscal_period: str
    filed: date
    end: date
    value: float
    form: str


def fetch_text(url: str, user_agent: str) -> str:
    request = Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "identity"})
    with urlopen(request, timeout=60) as response:  # noqa: S310 - fixed HTTPS URLs
        return response.read().decode("utf-8")


def parse_stooq_prices(csv_text: str, start: date) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for row in csv.DictReader(csv_text.splitlines()):
        row_date = datetime.strptime(row["Date"], "%Y-%m-%d").date()
        if row_date >= start:
            rows.append(row)
    return rows


def parse_eps_facts(facts_json: str) -> list[EpsFact]:
    data = json.loads(facts_json)
    eps_units = data["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"]
    # SEC has historically used USD/shares for this fact; fall back to the first unit if needed.
    units = eps_units.get("USD/shares") or next(iter(eps_units.values()))
    facts: list[EpsFact] = []
    seen: set[tuple[int, str, str]] = set()
    for item in units:
        form = item.get("form", "")
        fp = item.get("fp", "")
        fy = item.get("fy")
        if form not in {"10-Q", "10-K"} or fp not in {"Q1", "Q2", "Q3", "FY"} or fy is None:
            continue
        # Keep annual FY facts and single-quarter 10-Q facts. Multi-quarter 10-Q values
        # have a frame ending in YTD and would double count when summing quarters.
        frame = item.get("frame", "")
        if form == "10-Q" and not frame.endswith(fp):
            continue
        key = (int(fy), fp, item["filed"])
        if key in seen:
            continue
        seen.add(key)
        facts.append(
            EpsFact(
                fiscal_year=int(fy),
                fiscal_period=fp,
                filed=datetime.strptime(item["filed"], "%Y-%m-%d").date(),
                end=datetime.strptime(item["end"], "%Y-%m-%d").date(),
                value=float(item["val"]),
                form=form,
            )
        )
    return sorted(facts, key=lambda fact: (fact.fiscal_year, fact.end, fact.filed))


def latest_facts_by_period(facts: Iterable[EpsFact]) -> dict[tuple[int, str], EpsFact]:
    latest: dict[tuple[int, str], EpsFact] = {}
    for fact in facts:
        key = (fact.fiscal_year, fact.fiscal_period)
        if key not in latest or fact.filed > latest[key].filed:
            latest[key] = fact
    return latest


def quarterly_eps_timeline(facts: list[EpsFact]) -> list[tuple[date, float, str]]:
    latest = latest_facts_by_period(facts)
    quarters: dict[tuple[int, int], tuple[date, float, str]] = {}

    for (fy, fp), fact in latest.items():
        if fp.startswith("Q"):
            quarter = int(fp[1])
            quarters[(fy, quarter)] = (fact.filed, fact.value, f"{fy}{fp} filed {fact.filed}")

    for (fy, fp), annual in latest.items():
        if fp != "FY":
            continue
        prior = [quarters.get((fy, quarter)) for quarter in (1, 2, 3)]
        if all(prior):
            q4_value = annual.value - sum(item[1] for item in prior if item)
            quarters[(fy, 4)] = (annual.filed, q4_value, f"{fy}Q4 derived from FY filed {annual.filed}")

    timeline: list[tuple[date, float, str]] = []
    ordered_keys = sorted(quarters)
    for idx, key in enumerate(ordered_keys):
        if idx < 3:
            continue
        last_four = ordered_keys[idx - 3 : idx + 1]
        if last_four != consecutive_quarters(last_four[0], 4):
            continue
        components = [quarters[q] for q in last_four]
        available_on = max(component[0] for component in components)
        ttm_eps = sum(component[1] for component in components)
        source = "; ".join(component[2] for component in components)
        timeline.append((available_on, ttm_eps, source))
    return sorted(timeline)


def consecutive_quarters(start: tuple[int, int], count: int) -> list[tuple[int, int]]:
    fy, quarter = start
    result = []
    for _ in range(count):
        result.append((fy, quarter))
        quarter += 1
        if quarter == 5:
            fy += 1
            quarter = 1
    return result


def attach_pe(price_rows: list[dict[str, str]], eps_timeline: list[tuple[date, float, str]]) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    eps_index = -1
    for row in price_rows:
        row_date = datetime.strptime(row["Date"], "%Y-%m-%d").date()
        while eps_index + 1 < len(eps_timeline) and eps_timeline[eps_index + 1][0] <= row_date:
            eps_index += 1
        if eps_index < 0:
            ttm_eps = None
            pe = None
            eps_source = ""
        else:
            _, ttm_eps, eps_source = eps_timeline[eps_index]
            close = float(row["Close"])
            pe = close / ttm_eps if ttm_eps else None
        output.append(
            {
                "date": row["Date"],
                "close": row["Close"],
                "volume": row["Volume"],
                "ttm_diluted_eps": "" if ttm_eps is None else f"{ttm_eps:.4f}",
                "pe_ttm": "" if pe is None else f"{pe:.4f}",
                "eps_source": eps_source,
            }
        )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Download UNH daily historical trailing P/E from 2022 to today.")
    parser.add_argument("--start", default="2022-01-01", help="Start date in YYYY-MM-DD format.")
    parser.add_argument("--output", default="data/unh_daily_pe.csv", help="CSV output path.")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="User-Agent for SEC requests.")
    parser.add_argument("--prices-csv", help="Optional local Stooq-format prices CSV to use instead of downloading.")
    parser.add_argument("--facts-json", help="Optional local SEC companyfacts JSON to use instead of downloading.")
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d").date()
    price_text = Path(args.prices_csv).read_text(encoding="utf-8") if args.prices_csv else fetch_text(STOOQ_URL, args.user_agent)
    facts_text = Path(args.facts_json).read_text(encoding="utf-8") if args.facts_json else fetch_text(SEC_FACTS_URL, args.user_agent)
    prices = parse_stooq_prices(price_text, start)
    facts = parse_eps_facts(facts_text)
    eps_timeline = quarterly_eps_timeline(facts)
    output_rows = attach_pe(prices, eps_timeline)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["date", "close", "volume", "ttm_diluted_eps", "pe_ttm", "eps_source"])
        writer.writeheader()
        writer.writerows(output_rows)

    print(f"Wrote {len(output_rows)} rows to {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
