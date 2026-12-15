import io
import pandas as pd
import pytest

from services.feature_engineering import engineer_feature


def test_feature_transformations_preserve_source_and_handle_undefined_values():
    source = pd.DataFrame({"a": [4., -1., 8.], "b": [2., 0., 4.]})
    derived, details = engineer_feature(source, "divide", 0, 1, "ratio")
    assert "ratio" not in source
    assert derived["ratio"].iloc[0] == 2
    assert pd.isna(derived["ratio"].iloc[1])
    assert details["missing"] == 1
    logged, _ = engineer_feature(source, "log1p", 0, None, "log")
    assert pd.isna(logged["log"].iloc[1])
    with pytest.raises(ValueError):
        engineer_feature(source, "add", 0, 1, "a")


def test_date_components_use_utc_and_leave_invalid_values_missing():
    source = pd.DataFrame({"date": ["2024-01-01T23:00:00-02:00", "not-a-date"], "number": [1, 2]})
    derived, details = engineer_feature(source, "day", 0, None, "day_utc")
    assert derived["day_utc"].iloc[0] == 2
    assert pd.isna(derived["day_utc"].iloc[1])
    assert details["missing"] == 1
    assert "day_utc" not in source
    with pytest.raises(ValueError, match="date or text"):
        engineer_feature(source, "year", 1, None, "year")
