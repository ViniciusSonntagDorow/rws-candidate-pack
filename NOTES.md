# Notes

Of the 39 October invoices, 34 can be paid ($22,277.67) and 5 need a conversation first ($3,417.45). V209
worked but hasn't sent an invoice ($511.20). Known cost for the month is $26,106.10.

`output/` also gets `priced_entries.csv`, to trace any total, and `spend_by_project.csv`.

## Decisions

- **Work day = the vendor's local day when the entry started**, for both month and rate. With UTC days, V202,
  V214, V235 and V237 stop matching their invoices. No entry crosses midnight.
- **The latest version of an entry counts, even if saved after the invoice.** Using the older hours would hide
  the change, so I flag it instead.
- **I only hold an invoice if something is missing or doesn't add up.** Overlapping entries count as that, even
  if the amount matches. High hours or rates are unusual but possible, so they stay as "Pay".
- **Rounding differences are payable (V233, $0.04)**, but only if rounding each entry gives the exact invoice
  amount. A general tolerance could hide real errors.
- **One exception row per entry**, so each one can be traced.

Data problems I found:

- 8 repeated rows, 12 entries with more than one version, 4 entries outside October.
- V204 (+$23.70) and V207 (+$19.20): hours went up after the invoice was issued.
- V213: 12 entries overlap other work (14.5h).
- V223: no review rate for 3 entries (4.75h), so the cost is incomplete.
- V231: invoiced $45.00 more than the work logged.
- V209: no invoice, so `record_id` is blank.

## How I know the numbers are right

- 34 of the 39 invoices match my cost to the cent. Rounding, late edits and the missing rate account for the
  others, except V231.
- `exploration/check_costs.ipynb` recalculates every vendor without `etl.py` and gets the same costs.

## What I'd raise with the Head of Finance

1. **P-CEDAR spends around $2,300 extra on review.** Review is 46% of its hours, against 20% in the other
   projects. 21 of its 22 vendors logged review, so it's not one person.
2. **V213 may be charging the same hours twice, about $215.** All 9 of their entries on other projects overlap
   with P-DELTA work. No other vendor has overlaps.
3. **V239 costs about $447 more than at median rates.** It's the agreed rate, but someone should confirm it.

V208, V224 and V227 are also a third of the cost ($8,809), so I'd check their hours.

This data can't tell me what we got for these hours: there is nothing about output or quality.

## Next, and AI

- With another day: agree on a cutoff for timesheet edits, and keep a record of what was paid each month.
- Where AI helped: I used Claude Code for data profiling, the code and tests, and a draft of these notes.
- What I rejected: its first design, which mixed cleaning and pricing. I split it into transforms (one per table)
  and logic. Picking the latest version is a separate step, because older versions explain the late edits.
- Time: about 1h30 of development and 45 minutes of review, a bit over the 2 hours.
