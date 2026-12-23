# Vendor cost report

Compares the work vendors logged in October 2026 with their invoices, and tells Finance which ones can be paid,
which need a conversation first, and why.

My decisions and findings are in [NOTES.md](NOTES.md). The original brief is in
[README_ORIGINAL.md](README_ORIGINAL.md).

## Setup

You only need [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python 3.12 and the
dependencies on the first run, so there is no virtual environment to create.

```sh
# Windows
winget install --id=astral-sh.uv -e

# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new terminal and check it with `uv --version`.

## Run

From this folder:

```sh
uv run python etl.py
```

It writes these files to `output/`:

| File                   | What it has                                               |
|------------------------|-----------------------------------------------------------|
| `report.csv`           | One row per vendor: cost, invoice, status and explanation |
| `exceptions.csv`       | One row per problem someone needs to look at              |
| `priced_entries.csv`   | Rate and cost of each entry, to trace any total           |
| `spend_by_project.csv` | Hours and cost by project and task type                   |

To use another extract or another month:

```sh
uv run python etl.py --data-dir path/to/data --out-dir path/to/output --month 2026-11
```

## Tests

```sh
uv run pytest -q
```

## Notebooks

They are saved with their results, so you can read them without running anything.

- [exploration.ipynb](exploration/exploration.ipynb): looking for problems in the data.
- [check_costs.ipynb](exploration/check_costs.ipynb): calculates the costs again without `etl.py`. Run `etl.py`
  first.

```sh
uv run --with jupyter jupyter lab
```
