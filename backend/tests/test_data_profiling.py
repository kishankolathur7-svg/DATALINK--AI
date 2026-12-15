import json

import numpy as np
import pandas as pd
import pytest

from services.data_profiling import profile_dataset


def test_basic_profile():

    dataframe = pd.DataFrame({
        "marks": [80, 80, None, 60],
        "name": ["A", "A", "B", "C"]
    })

    result = profile_dataset(dataframe)

    assert result["summary"]["rows"] == 4

    assert result["summary"]["columns"] == 2

    assert result["summary"]["missing_values"] == 1

    assert result["summary"]["duplicate_rows"] == 1


def test_numeric_statistics():

    dataframe = pd.DataFrame({
        "marks": [10, 20, 30]
    })

    result = profile_dataset(dataframe)

    statistics = result["columns"][0]["statistics"]

    assert statistics["mean"] == 20

    assert statistics["median"] == 20

    assert statistics["min"] == 10

    assert statistics["max"] == 30

    assert statistics["std"] == pytest.approx(10)


def test_column_types():

    dataframe = pd.DataFrame({

        "marks": [10, 20],

        "department": ["CSE", "ECE"],

        "active": [True, False],

        "date": pd.to_datetime([
            "2026-01-01",
            "2026-01-02"
        ])
    })

    result = profile_dataset(dataframe)

    assert result["column_types"]["numeric"] == 1

    assert result["column_types"]["categorical"] == 1

    assert result["column_types"]["boolean"] == 1

    assert result["column_types"]["datetime"] == 1


def test_empty_dataset():

    dataframe = pd.DataFrame({
        "marks": pd.Series(dtype=float)
    })

    result = profile_dataset(dataframe)

    assert result["summary"]["rows"] == 0

    assert result["summary"]["missing_percentage"] is None

    assert result["columns"][0]["statistics"]["mean"] is None


def test_json_safe_output():

    dataframe = pd.DataFrame({
        "marks": [10, np.inf, -np.inf, None]
    })

    result = profile_dataset(dataframe)

    statistics = result["columns"][0]["statistics"]

    assert statistics["non_finite_count"] == 2

    assert statistics["mean"] == 10

    json.dumps(result, allow_nan=False)


def test_original_dataframe_unchanged():

    dataframe = pd.DataFrame({
        "marks": [10, None, 30]
    })

    original = dataframe.copy(deep=True)

    profile_dataset(dataframe)

    pd.testing.assert_frame_equal(
        dataframe,
        original
    )