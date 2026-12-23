"""Setup check: the pipeline runs end to end and writes both files. Add your own checks alongside."""

import pandas as pd

import etl


def test_writes_both_outputs(tmp_path):
    etl.main(["--out-dir", str(tmp_path)])

    report = pd.read_csv(tmp_path / "report.csv")
    exceptions = pd.read_csv(tmp_path / "exceptions.csv")
    assert set(etl.REPORT_COLUMNS) <= set(report.columns)
    assert set(etl.EXCEPTION_COLUMNS) <= set(exceptions.columns)
