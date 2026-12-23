from decimal import Decimal

import pandas as pd
import pytest

import etl

COLUMNS = {
    "vendors": ["vendor_id", "timezone"],
    "work_entries": ["entry_id", "vendor_id", "project", "task_type", "started_at", "hours", "source_updated_at"],
    "rates": ["vendor_id", "task_type", "hourly_rate_usd", "effective_from"],
    "invoices": ["invoice_id", "vendor_id", "month", "amount_usd", "issued_at"],
}
RATE = ("V1", "annotation", "10", "2026-01-01")


def work(entry_id="E1", started="2026-10-10T09:00:00Z", hours="2", updated="2026-10-20T00:00:00Z", task="annotation"):
    return (entry_id, "V1", "P", task, started, hours, updated)


def invoice(amount, invoice_id="I1", issued="2026-11-01T12:00:00Z"):
    return (invoice_id, "V1", "2026-10", amount, issued)


def run(entries, invoices=(), rates=(RATE,), timezone="UTC"):
    """(the V1 report row or None, exceptions)"""
    data = {"vendors": [("V1", timezone)], "work_entries": entries, "rates": rates, "invoices": invoices}
    sources = {name: pd.DataFrame(list(rows), columns=COLUMNS[name], dtype=str) for name, rows in data.items()}
    report, exceptions = etl.build_report(sources)
    return (report.iloc[0] if len(report) else None), exceptions


def test_matching_invoice_is_payable():
    row, exceptions = run([work()], [invoice("20")])
    assert (row.status, row.known_cost_usd, row.cost_complete) == (etl.PAY, Decimal("20.00"), True)
    assert exceptions.empty


@pytest.mark.parametrize("order", [1, -1])
def test_latest_version_wins_whatever_the_file_order_and_repeats_count_once(order):
    old, new = work(hours="3"), work(hours="2", updated="2026-10-21T00:00:00Z")
    row, _ = run([old, new, new][::order], [invoice("20.00")])
    assert row.known_cost_usd == Decimal("20.00")


def test_same_version_written_differently_counts_once():
    row, exceptions = run([work(hours="1.5"), work(hours="1.50")], [invoice("15")])
    assert row.status == etl.PAY
    assert exceptions.empty


def test_transform_keeps_old_versions_and_bad_values():
    rows = [work(hours="3"), work(hours="oops", updated="2026-10-21T00:00:00Z")]
    df = etl.transform_work_entries(pd.DataFrame(rows, columns=COLUMNS["work_entries"], dtype=str))
    assert list(df["hours"]) == [Decimal("3"), None]


def test_two_versions_saved_at_the_same_moment_are_not_guessed():
    row, exceptions = run([work(hours="3"), work(hours="2")], [invoice("20")])
    assert not row.cost_complete
    assert list(exceptions.category) == ["UNUSABLE_ENTRY"]


@pytest.mark.parametrize(
    "timezone, started, counts",
    [
        ("Asia/Manila", "2026-09-30T22:00:00Z", True),  # already 1 October there
        ("Asia/Manila", "2026-10-31T22:00:00Z", False),  # already 1 November
        ("America/Los_Angeles", "2026-11-01T01:00:00Z", True),  # still 31 October
        ("Europe/London", "2026-09-30T23:30:00Z", True),  # 00:30 on 1 October, summer time
        ("Europe/London", "2026-10-31T23:30:00Z", True),  # still October, winter time
    ],
)
def test_month_is_the_vendors_local_month(timezone, started, counts):
    row, _ = run([work(started=started)], timezone=timezone)
    assert (row is not None) == counts


def test_rate_applies_from_its_first_local_day():
    rates = [RATE, ("V1", "annotation", "20", "2026-10-15")]
    entries = [
        work("E1", "2026-10-14T15:59:00Z", "1"),  # 23:59 on the 14th in Manila
        work("E2", "2026-10-14T17:00:00Z", "1"),  # 01:00 on the 15th
    ]
    row, _ = run(entries, rates=rates, timezone="Asia/Manila")
    assert row.known_cost_usd == Decimal("30.00")


def test_rounds_once_and_half_up():
    rates = [("V1", "annotation", "10.05", "2026-01-01")]
    one, _ = run([work(hours="0.5")], rates=rates)
    two, _ = run([work("E1", hours="0.5"), work("E2", "2026-10-11T09:00:00Z", "0.5")], rates=rates)
    assert one.known_cost_usd == Decimal("5.03")  # 5.025
    assert two.known_cost_usd == Decimal("10.05")  # not 5.03 + 5.03


def test_invoice_rounded_per_entry_is_payable():
    rates = [("V1", "annotation", "10.05", "2026-01-01")]
    entries = [work("E1", hours="0.5"), work("E2", "2026-10-11T09:00:00Z", "0.5")]
    assert run(entries, [invoice("10.06")], rates)[0].status == etl.PAY
    assert run(entries, [invoice("10.07")], rates)[0].status == etl.QUERY


@pytest.mark.parametrize(
    "rates, category",
    [
        ([("V1", "annotation", "10", "2026-10-11")], "MISSING_RATE"),  # starts the day after
        ([("V1", "review", "10", "2026-01-01")], "MISSING_RATE"),
        ([RATE, ("V1", "annotation", "11", "2026-01-01")], "UNUSABLE_RATE"),
        ([RATE, ("V1", "annotation", "tbc", "2026-10-01")], "UNUSABLE_RATE"),  # don't fall back to 10
    ],
)
def test_never_prices_at_a_guessed_rate(rates, category):
    row, exceptions = run([work()], [invoice("20")], rates)
    assert (row.known_cost_usd, row.cost_complete, row.status) == (Decimal("0.00"), False, etl.QUERY)
    assert list(exceptions.category) == [category]


@pytest.mark.parametrize("bad", [work(hours="-1"), work(hours=""), work(started="soon")])
def test_unusable_entry_makes_the_cost_incomplete(bad):
    row, exceptions = run([bad], [invoice("20")])
    assert not row.cost_complete
    assert list(exceptions.category) == ["UNUSABLE_ENTRY"]


def test_edit_after_invoice_is_named_as_the_cause():
    edited = work(hours="3", updated="2026-11-01T13:00:00Z")
    row, exceptions = run([work(), edited], [invoice("20")])
    assert (row.status, row.known_cost_usd) == (etl.QUERY, Decimal("30.00"))
    assert list(exceptions.category) == ["EDITED_AFTER_INVOICE"]
    assert "from 2h of annotation to 3h of annotation" in exceptions.reason[0]
    assert list(run([work(), edited], [invoice("21")])[1].category) == ["INVOICE_MISMATCH"]


@pytest.mark.parametrize(
    "entries, invoices, status, categories, amount",
    [
        ([work()], [], etl.NO_INVOICE, ["NO_INVOICE"], ""),
        ([], [invoice("20")], etl.QUERY, ["INVOICE_WITHOUT_WORK"], Decimal("20.00")),
        ([work()], [invoice("20"), invoice("20")], etl.PAY, [], Decimal("20.00")),  # same row twice
        ([work()], [invoice("20"), invoice("20", "I2")], etl.QUERY, ["MULTIPLE_INVOICES"] * 2, Decimal("40.00")),
        ([work()], [invoice("n/a")], etl.QUERY, ["UNUSABLE_INVOICE"], ""),
    ],
)
def test_invoice_problems(entries, invoices, status, categories, amount):
    row, exceptions = run(entries, invoices)
    assert (row.status, row.invoice_amount_usd) == (status, amount)
    assert list(exceptions.category) == categories


def test_overlapping_work_holds_a_matching_invoice_but_back_to_back_does_not():
    first = work("E1", "2026-10-10T09:00:00Z", "2")
    row, exceptions = run([first, work("E2", "2026-10-10T10:30:00Z", "2")], [invoice("40")])
    assert row.status == etl.QUERY
    assert list(exceptions.record_id) == ["E2"]
    assert "0.50h" in exceptions.reason[0]
    assert run([first, work("E2", "2026-10-10T11:00:00Z", "2")], [invoice("40")])[0].status == etl.PAY


def test_entry_cancelled_to_zero_hours_is_not_an_overlap():
    row, exceptions = run([work("E1"), work("E2", "2026-10-10T10:00:00Z", "0")], [invoice("20")])
    assert row.status == etl.PAY
    assert exceptions.empty


def test_entries_without_an_id_are_not_priced():
    row, exceptions = run([work(""), work("", "2026-10-11T09:00:00Z")], [invoice("40")])
    assert (row.status, row.cost_complete) == (etl.QUERY, False)
    assert list(exceptions.category) == ["UNUSABLE_ENTRY"]


def test_invoice_with_an_unreadable_month_is_not_ignored():
    row, exceptions = run([work()], [("I1", "V1", "Oct 2026", "20", "2026-11-01T12:00:00Z")])
    assert row.status == etl.QUERY
    assert list(exceptions.category) == ["UNUSABLE_INVOICE"]


def test_conflicting_timezones_are_not_guessed(supplied):
    extra = pd.DataFrame([("V214", "Asia/Manila")], columns=COLUMNS["vendors"])
    vendors = pd.concat([supplied["vendors"], extra])
    report, _ = etl.build_report({**supplied, "vendors": vendors})
    assert not report.set_index("vendor_id").cost_complete["V214"]


def test_vendor_without_a_timezone_is_not_priced():
    row, exceptions = run([work()], [invoice("20")], timezone="Mars/Base")
    assert not row.cost_complete
    assert list(exceptions.category) == ["UNKNOWN_TIMEZONE"]


@pytest.fixture(scope="module")
def supplied():
    return etl.load_sources(etl.ROOT / "data")


def test_supplied_extract_statuses(supplied):
    report, _ = etl.build_report(supplied)
    assert report.vendor_id.is_unique and len(report) == 40
    not_payable = report[report.status != etl.PAY].set_index("vendor_id").status.to_dict()
    assert not_payable == {
        "V204": etl.QUERY,
        "V207": etl.QUERY,
        "V209": etl.NO_INVOICE,
        "V213": etl.QUERY,
        "V223": etl.QUERY,
        "V231": etl.QUERY,
    }


def test_one_vendor_worked_out_by_hand(supplied):
    """V231 has one rate per task type: 16.5h of annotation and 4.3h of review."""
    report, _ = etl.build_report(supplied)
    annotation = Decimal("16.5") * Decimal("13.60")
    review = Decimal("4.3") * Decimal("17.60")
    assert report.set_index("vendor_id").known_cost_usd["V231"] == annotation + review == Decimal("300.08")


def test_row_order_does_not_change_the_result(supplied):
    shuffled = {name: df.sample(frac=1, random_state=7) for name, df in supplied.items()}
    for expected, actual in zip(etl.build_report(supplied), etl.build_report(shuffled)):
        pd.testing.assert_frame_equal(expected, actual)


def test_audit_trail_adds_up_to_the_report(tmp_path):
    etl.main(["--out-dir", str(tmp_path)])
    entries = pd.read_csv(tmp_path / "priced_entries.csv", dtype=str, keep_default_na=False)
    report = pd.read_csv(tmp_path / "report.csv", dtype=str)
    for row in report.itertuples():
        costs = entries[(entries.vendor_id == row.vendor_id) & (entries.cost_usd != "")].cost_usd
        assert etl.to_cents(sum(map(Decimal, costs))) == Decimal(row.known_cost_usd)
