import pandas as pd
import pytest
from services.drift import compare_datasets


def test_drift_distances_and_missing_rates():
    reference = pd.DataFrame({"n": [1., 2., 3., None], "c": ["a", "a", "b", None]})
    current = pd.DataFrame({"n": [10., 11., 12., 13.], "c": ["b", "b", "b", "b"]})
    result = compare_datasets(reference, current)
    numeric, categorical = result["columns"]
    assert numeric["ks_statistic"] == 1
    assert numeric["reference_missing_rate"] == .25
    assert categorical["total_variation"] == pytest.approx(2 / 3)
    assert compare_datasets(reference, reference)["columns"][0]["ks_statistic"] == 0


def test_drift_rejects_empty_inputs():
    with pytest.raises(ValueError):
        compare_datasets(pd.DataFrame(), pd.DataFrame({"x": [1]}))
