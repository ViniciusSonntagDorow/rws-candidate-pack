# Train AI Data Engineering Assessment

Thanks for taking the time to complete the assessment. We believe this
should take about 90 minutes. This is a new assessment for us though
if you get to 2 hours please stop and let us know.

## Background

Assume we're a UK company and our vendors are individuals around the
world who do paid work on AI training data: they annotate data, or
review other vendors' annotations, on one or more of our projects.

We pay each vendor by the hour, in USD, at a rate agreed for each task
type.  Vendors log their work in a timesheet tool and send us one
invoice a month.  Work, rates and invoices live in separate systems,
and we have been given an export of each.

Our finance team needs to know which October invoices they can pay,
which need a conversation first, and why. They'd also like to
understand where the money is going.

To that end we'd like to create the following consolidated files:

**`report.csv`**: one row per vendor and month, for every vendor with
October work or an October invoice.

| Column               | Meaning                                                               |
|----------------------|-----------------------------------------------------------------------|
| `vendor_id`, `month` | The vendor-month                                                      |
| `known_cost_usd`     | Cost of the work you can price, rounded as above                      |
| `invoice_amount_usd` | The invoiced amount; blank if there's no invoice                      |
| `cost_complete`      | `True` if you could price all of that month's work, otherwise `False` |
| `status`             | Your short label for Finance                                          |
| `explanation`        | What Finance can rely on, or what they need to look into              |

**`exceptions.csv`**: one row per problem someone needs to look at.

| Column      | Meaning                                          |
|-------------|--------------------------------------------------|
| `vendor_id` | The vendor affected                              |
| `record_id` | The entry or invoice ID, so someone can trace it |
| `category`  | Your category                                    |
| `reason`    | Plain-language explanation and what to do next   |


Feel free to use AI assistants to help you, we're particularly
interested in how you think about problems, so a Notes.md file is very
useful.

We've provided a scaffold in `etl.py`.

Good luck and thanks again!


## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then from this folder:

```sh
uv run python etl.py    # writes output/report.csv and output/exceptions.csv (empty for now)
uv run pytest -q        # 1 passed: the setup check
```

The first run installs Python 3.12 and pandas for you. Add anything else you
want with `uv add` (for example `uv add jupyter matplotlib`). Without uv, use
Python 3.11 or 3.12 and `pip install -r requirements.txt`.


## The Data

Everything is in `data/`. It was extracted at **2026-11-02 06:00 UTC**.

| File               | Columns                                                                                                                                                                   |
|--------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `vendors.csv`      | `vendor_id`; `timezone`: where the vendor works, as an IANA name such as `Asia/Manila`                                                                                    |
| `work_entries.csv` | `entry_id`; `vendor_id`; `project`; `task_type`: `annotation` or `review`; `started_at`: UTC; `hours`; `source_updated_at`: UTC, when this version of the entry was saved |
| `rates.csv`        | `vendor_id`; `task_type`; `hourly_rate_usd`; `effective_from`: the first day this rate applies                                                                            |
| `invoices.csv`     | `invoice_id`; `vendor_id`; `month`: YYYY-MM; `amount_usd`; `issued_at`: UTC                                                                                               |

What we know about how the business works:

- Each hour of work is paid at the vendor's rate for that task type **on the day
  the work was done**, and belongs to the invoice for **the month it was done in**.
- Rates can change on any day. A new rate applies from its `effective_from`.
- Vendors can edit an entry after logging it. The timesheet tool exports every
  saved version, and sometimes exports the same version twice.
- Finance's policy is to sum hours × rate for the vendor's month, then round once
  to the cent, half up.
- We never pay hours at a guessed rate. If we don't know a rate, the cost isn't known.

The extract is real-world messy. We haven't listed the problems. Where this
brief doesn't settle something, make a reasonable decision, apply it
consistently, and say what you chose and why in `NOTES.md`.

## Send Back

A zip or Git repository with your code, tests, `NOTES.md` and any exploration
code or notebook. Leave out `.venv/` and `output/`.

In the follow-up conversation you'll walk us through a number, and we'll
change a requirement to see how your code holds up.
