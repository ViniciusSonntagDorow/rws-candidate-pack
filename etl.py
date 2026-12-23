"""Vendor costs: from the four source files to a report Finance can act on.

    uv run python etl.py
    uv run python etl.py --data-dir path/to/data --out-dir path/to/output --month 2026-11
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parent
DEFAULT_MONTH = "2026-10"
SOURCES = ("vendors", "work_entries", "rates", "invoices")
REPORT_COLUMNS = [
    "vendor_id",
    "month",
    "known_cost_usd",
    "invoice_amount_usd",
    "cost_complete",
    "status",
    "explanation",
]
EXCEPTION_COLUMNS = ["vendor_id", "record_id", "category", "reason"]
ENTRY_COLUMNS = [
    "entry_id",
    "vendor_id",
    "project",
    "task_type",
    "started_at",
    "work_date",
    "month",
    "hours",
    "rate_usd",
    "cost_usd",
    "problem",
    "problem_detail",
    "source_updated_at",
]

PAY = "Pay"
QUERY = "Query first"
NO_INVOICE = "No invoice"


# helpers


def load_sources(data_dir: Path) -> dict[str, pd.DataFrame]:
    """Every source file, with every value read as text."""
    return {
        name: pd.read_csv(data_dir / f"{name}.csv", dtype=str, keep_default_na=False)
        for name in SOURCES
    }


def strip_text(df: pd.DataFrame) -> pd.DataFrame:
    return df.apply(lambda column: column.str.strip())


def drop_repeats(df: pd.DataFrame) -> pd.DataFrame:
    """Drop exact duplicate rows."""
    return df.drop_duplicates().reset_index(drop=True)


def to_decimal(text: str) -> Decimal | None:
    """Text to Decimal. None if it's negative or not a number."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() and value >= 0 else None


def to_utc(column: pd.Series) -> pd.Series:
    return pd.to_datetime(column, utc=True, format="ISO8601", errors="coerce")


def to_timezone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        return None


def to_cents(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def total(values) -> Decimal:
    """Sum, skipping None."""
    return sum((v for v in values if v is not None), Decimal(0))


def exception(vendor_id: str, record_id: str, category: str, reason: str) -> dict[str, str]:
    return {"vendor_id": vendor_id, "record_id": record_id, "category": category, "reason": reason}


# transform (bad values become empty, don't drop them here)


def transform_vendors(df: pd.DataFrame) -> pd.DataFrame:
    """One row per vendor. No timezone if it's invalid or conflicting."""
    df = strip_text(df)
    df["timezone"] = df["timezone"].map(to_timezone)
    df = drop_repeats(df)
    df.loc[df["vendor_id"].duplicated(keep=False), "timezone"] = None
    return df.drop_duplicates("vendor_id")


def transform_rates(df: pd.DataFrame) -> pd.DataFrame:
    df = strip_text(df)
    df["task_type"] = df["task_type"].str.lower()
    df["hourly_rate_usd"] = df["hourly_rate_usd"].map(to_decimal)
    df["effective_from"] = pd.to_datetime(df["effective_from"], format="%Y-%m-%d", errors="coerce")
    return drop_repeats(df)


def transform_invoices(df: pd.DataFrame) -> pd.DataFrame:
    df = strip_text(df)
    df["month"] = df["month"].where(df["month"].str.fullmatch(r"\d{4}-(0[1-9]|1[0-2])"), "")
    df["amount_usd"] = df["amount_usd"].map(to_decimal)
    df["issued_at"] = to_utc(df["issued_at"])
    return drop_repeats(df)


def transform_work_entries(df: pd.DataFrame) -> pd.DataFrame:
    """Keeps all saved versions, latest_versions() picks the right one later."""
    df = strip_text(df)
    df["task_type"] = df["task_type"].str.lower()
    df["hours"] = df["hours"].map(to_decimal)
    df["started_at"] = to_utc(df["started_at"])
    df["source_updated_at"] = to_utc(df["source_updated_at"])
    return drop_repeats(df)


def transform(sources: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {
        "vendors": transform_vendors(sources["vendors"]),
        "work_entries": transform_work_entries(sources["work_entries"]),
        "rates": transform_rates(sources["rates"]),
        "invoices": transform_invoices(sources["invoices"]),
    }


def latest_versions(df: pd.DataFrame) -> pd.DataFrame:
    """Last saved version of each entry. `unclear` = can't tell which one is the last."""
    tied = df.duplicated(["vendor_id", "entry_id", "source_updated_at"], keep=False)
    df = df.assign(unclear=tied | df["source_updated_at"].isna() | (df["entry_id"] == ""))
    # NaT sorts last, so those get flagged
    return df.sort_values("source_updated_at").drop_duplicates(["vendor_id", "entry_id"], keep="last")


# logic


def find_rate(df: pd.DataFrame, vendor_id: str, task_type: str, day: str):
    """Returns (rate, problem, detail). Rate is None if it's missing or conflicting, never a guess."""
    agreed = df[(df["vendor_id"] == vendor_id) & (df["task_type"] == task_type)]
    if agreed["effective_from"].isna().any():
        return None, "UNUSABLE_RATE", f"a {task_type} rate has an unreadable start date"

    started = agreed[agreed["effective_from"] <= pd.Timestamp(day)]
    if started.empty:
        return None, "MISSING_RATE", f"no {task_type} rate is on file for {day}"

    start = started["effective_from"].max()
    rates = set(started.loc[started["effective_from"] == start, "hourly_rate_usd"])
    if len(rates) > 1 or None in rates:
        return None, "UNUSABLE_RATE", f"the {task_type} rate from {start:%Y-%m-%d} is conflicting or unreadable"
    return rates.pop(), "", ""


def price_work(tables: dict[str, pd.DataFrame], as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per entry (all months) with the local day, rate and cost.

    If an entry can't be priced, cost is None and `problem` says why.
    as_of: only use versions saved up to that time, to see what the vendor saw when invoicing.
    """
    work = tables["work_entries"]
    if as_of is not None:
        work = work[work["source_updated_at"] <= as_of]
    work = latest_versions(work).merge(tables["vendors"], on="vendor_id", how="left", validate="many_to_one")

    rows = []
    for entry in work.itertuples():
        # no timezone: use UTC just to get the month, it won't be priced
        has_timezone = not pd.isna(entry.timezone)
        day = ""
        if not pd.isna(entry.started_at):
            day = entry.started_at.tz_convert(entry.timezone if has_timezone else "UTC").strftime("%Y-%m-%d")

        rate = None
        if entry.unclear:
            problem, detail = "UNUSABLE_ENTRY", "we can't tell which saved version is the latest"
        elif not day:
            problem, detail = "UNUSABLE_ENTRY", "the start time is unreadable"
        elif entry.hours is None:
            problem, detail = "UNUSABLE_ENTRY", "the hours are not a valid amount"
        elif not has_timezone:
            problem, detail = "UNKNOWN_TIMEZONE", "vendors.csv does not give one valid time zone for the vendor"
        else:
            rate, problem, detail = find_rate(tables["rates"], entry.vendor_id, entry.task_type, day)

        rows.append({
            "entry_id": entry.entry_id,
            "vendor_id": entry.vendor_id,
            "project": entry.project,
            "task_type": entry.task_type,
            "started_at": entry.started_at,
            "work_date": day,
            "month": day[:7],
            "hours": entry.hours,
            "rate_usd": rate,
            "cost_usd": None if rate is None else entry.hours * rate,
            "problem": problem,
            "problem_detail": detail,
            "source_updated_at": entry.source_updated_at,
        })
    priced = pd.DataFrame(rows, columns=ENTRY_COLUMNS, dtype=object)  # object, so pandas keeps Decimal and None
    return priced.sort_values(["vendor_id", "work_date", "entry_id"])


def in_month(df: pd.DataFrame, month: str) -> pd.DataFrame:
    """Rows from the month, plus the ones without a valid date (could be from it)."""
    return df[df["month"].isin([month, ""])]


def check_unpriced(df: pd.DataFrame) -> list[dict]:
    """One exception per entry without a price."""
    problems = []
    for e in df[df["problem"] != ""].itertuples():
        fix = "Correct it at source"
        if e.problem == "MISSING_RATE":
            fix = "Get the agreed rate from whoever manages this vendor and add it to the rates file"
        size = "unknown hours" if e.hours is None else f"{e.hours}h"
        problems.append(exception(
            e.vendor_id, e.entry_id, e.problem,
            f"Can't price this {e.task_type} entry ({size}, {e.work_date or 'no date'}): "
            f"{e.problem_detail}. {fix}, then rerun.",
        ))
    return problems


def check_overlaps(df: pd.DataFrame) -> tuple[str, list[dict]]:
    """Entries that start before the previous one ended. Returns (note, exceptions)."""
    problems = []
    hours_twice = cost_twice = Decimal(0)
    previous_id, previous_end = None, None
    for e in df[df["started_at"].notna()].sort_values(["started_at", "entry_id"]).itertuples():
        if not e.hours:  # 0h or invalid
            continue
        end = e.started_at + timedelta(hours=float(e.hours))
        if previous_end is not None and e.started_at < previous_end:
            shared = min(end, previous_end) - e.started_at
            hours = Decimal(round(shared.total_seconds())) / 3600
            hours_twice += hours
            cost_twice += hours * (e.rate_usd or 0)
            problems.append(exception(
                e.vendor_id, e.entry_id, "OVERLAPPING_WORK",
                f"This {e.project} entry on {e.work_date} starts before {previous_id} ends: "
                f"{hours:.2f}h covered twice. Ask the vendor which hours are right.",
            ))
        if previous_end is None or end > previous_end:
            previous_id, previous_end = e.entry_id, end

    if not problems:
        return "", []
    note = (
        f" However, {len(problems)} entries overlap other work by the same vendor: "
        f"{hours_twice:.2f}h, about ${to_cents(cost_twice)}, may be billed twice."
    )
    return note, problems


def check_late_edits(entries, invoice, month, tables) -> list[dict]:
    """Edits made after the invoice, only if they explain the whole difference."""
    late = entries[entries["source_updated_at"] > invoice.issued_at]
    if late.empty:
        return []

    before = in_month(price_work(tables, as_of=invoice.issued_at), month)
    before = before[before["vendor_id"] == invoice.vendor_id]
    if (before["problem"] != "").any() or to_cents(total(before["cost_usd"])) != invoice.amount_usd:
        return []

    old = {e.entry_id: f"{e.hours}h of {e.task_type}" for e in before.itertuples()}
    problems = []
    for e in late.itertuples():
        change = "was added"
        if e.entry_id in old:
            change = f"was changed from {old[e.entry_id]} to {e.hours}h of {e.task_type}"
        problems.append(exception(
            e.vendor_id, e.entry_id, "EDITED_AFTER_INVOICE",
            f"This entry {change} on {e.source_updated_at:%Y-%m-%d %H:%M} UTC, after "
            f"{invoice.invoice_id} was issued. Confirm the change with the project lead, then ask "
            f"the vendor for a corrected invoice, or to revert the entry if the change is wrong.",
        ))
    return problems


def check_invoice(vendor_id, entries, invoices, month, tables) -> tuple[str, str, list[dict]]:
    """Returns (status, explanation, exceptions). Stops at the first problem."""
    cost = to_cents(total(entries["cost_usd"]))
    unpriced = entries[entries["problem"] != ""]

    if invoices.empty:
        explanation = "Work was logged but no invoice has arrived, so there is nothing to pay yet."
        if not unpriced.empty:
            explanation += f" The known cost leaves out {len(unpriced)} entries we can't price."
        return NO_INVOICE, explanation, [exception(
            vendor_id, "", "NO_INVOICE",
            f"${cost} of priced work in {month} ({len(entries)} entries) has no invoice. "
            f"Ask the vendor for one, and accrue the cost meanwhile.",
        )]

    if len(invoices) > 1:
        explanation = f"There are {len(invoices)} invoices for one month; the amount shown is their total."
        return QUERY, explanation, [
            exception(
                vendor_id, invoice_id, "MULTIPLE_INVOICES",
                f"One of {len(invoices)} invoices for {month}; we expect one a month. "
                f"Ask the vendor which one stands before paying any.",
            )
            for invoice_id in invoices["invoice_id"]
        ]

    invoice = next(invoices.itertuples())
    amount = invoice.amount_usd

    if amount is None or invoice.month != month:
        return QUERY, "The invoice's month or amount can't be read, so we can't check it.", [exception(
            vendor_id, invoice.invoice_id, "UNUSABLE_INVOICE",
            "The month or the amount is not valid. Check the original invoice.",
        )]

    if entries.empty:
        return QUERY, "There is an invoice but no work logged for the month.", [exception(
            vendor_id, invoice.invoice_id, "INVOICE_WITHOUT_WORK",
            f"Invoiced ${amount} with no timesheet entries in {month}. Ask the vendor what it is for.",
        )]

    if not unpriced.empty:
        explanation = (
            f"We can't confirm this invoice: {len(unpriced)} of {len(entries)} entries can't be priced, "
            f"so the known cost is only part of the total."
        )
        hours = total(unpriced["hours"])
        one_missing_rate = set(unpriced["problem"]) == {"MISSING_RATE"} and unpriced["task_type"].nunique() == 1
        if one_missing_rate and hours and amount > cost:
            # just a hint for Finance, not used in the cost
            explanation += (
                f" The invoice leaves ${amount - cost} for those {hours}h, which implies about "
                f"${to_cents((amount - cost) / hours)}/h; check that against the vendor's agreement."
            )
        return QUERY, explanation, []

    if amount == cost:
        return PAY, f"The invoice matches our cost to the cent ({len(entries)} entries, all priced).", []

    difference = abs(amount - cost)
    if amount == total(to_cents(c) for c in entries["cost_usd"]):
        return PAY, (
            f"The invoice differs from our cost by ${difference} only because the vendor rounded "
            f"each entry to the cent; our policy rounds once, on the total. The hours and rates agree."
        ), []

    gap = f"The invoice is ${difference} {'more' if amount > cost else 'less'} than our cost of ${cost}"
    late_edits = check_late_edits(entries, invoice, month, tables)
    if late_edits:
        return QUERY, (
            f"{gap}. It matches the timesheet as it stood when the invoice was issued; "
            f"{len(late_edits)} timesheet edit(s) made afterwards account for the whole difference."
        ), late_edits

    explanation = f"{gap}. All the work is priced, and we found no rounding or later edit that explains it."
    return QUERY, explanation, [exception(
        vendor_id, invoice.invoice_id, "INVOICE_MISMATCH",
        f"Invoiced ${amount} but the timesheet comes to ${cost}. Ask the vendor what the "
        f"${difference} difference is for before paying.",
    )]


def build_report(
    sources: dict[str, pd.DataFrame], month: str = DEFAULT_MONTH
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (report, exceptions) for one month. README_ORIGINAL.md describes the columns."""
    tables = transform(sources)
    all_entries = in_month(price_work(tables), month)
    all_invoices = in_month(tables["invoices"], month)

    rows, exceptions = [], []
    for vendor_id in sorted(set(all_entries["vendor_id"]) | set(all_invoices["vendor_id"])):
        entries = all_entries[all_entries["vendor_id"] == vendor_id]
        invoices = all_invoices[all_invoices["vendor_id"] == vendor_id]

        unpriced = check_unpriced(entries)
        status, explanation, invoice_problems = check_invoice(vendor_id, entries, invoices, month, tables)
        overlap_note, overlaps = check_overlaps(entries)
        if overlaps and status == PAY:
            status = QUERY

        amounts = list(invoices["amount_usd"])
        rows.append({
            "vendor_id": vendor_id,
            "month": month,
            "known_cost_usd": to_cents(total(entries["cost_usd"])),
            "invoice_amount_usd": to_cents(total(amounts)) if amounts and None not in amounts else "",
            "cost_complete": not unpriced,
            "status": status,
            "explanation": explanation + overlap_note,
        })
        exceptions += unpriced + invoice_problems + overlaps

    return pd.DataFrame(rows, columns=REPORT_COLUMNS), pd.DataFrame(exceptions, columns=EXCEPTION_COLUMNS)


def spend_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Hours and cost by project and task type."""
    everything = total(df["cost_usd"])
    rows = []
    for (project, task_type), group in df.groupby(["project", "task_type"]):
        priced = group[group["problem"] == ""]
        cost = total(priced["cost_usd"])
        rows.append({
            "project": project,
            "task_type": task_type,
            "vendors": group["vendor_id"].nunique(),
            "priced_hours": total(priced["hours"]),
            "known_cost_usd": to_cents(cost),
            "share_of_cost_pct": round(100 * cost / everything, 1) if everything else "",
            "unpriced_entries": len(group) - len(priced),
        })
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build the vendor cost report.")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "output")
    parser.add_argument("--month", default=DEFAULT_MONTH, help="YYYY-MM (default: %(default)s)")
    args = parser.parse_args(argv)

    sources = load_sources(args.data_dir)
    report, exceptions = build_report(sources, args.month)
    entries = in_month(price_work(transform(sources)), args.month)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    report.to_csv(args.out_dir / "report.csv", index=False)
    exceptions.to_csv(args.out_dir / "exceptions.csv", index=False)
    entries.to_csv(args.out_dir / "priced_entries.csv", index=False)
    spend_summary(entries).to_csv(args.out_dir / "spend_by_project.csv", index=False)

    print(f"{len(report)} report rows, {len(exceptions)} exceptions -> {args.out_dir}")
    for status, count in report["status"].value_counts().items():
        print(f"  {status}: {count}")


if __name__ == "__main__":
    main()
