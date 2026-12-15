import json

import numpy as np
import pandas as pd
import pytest

from services.intelligent_repair import (
    repair_dataset,
    benchmark_repairs
)


def sample_dataframe():

    return pd.DataFrame({

        "feature_a": [
            1, 2, None, 4, 5, 6
        ],

        "feature_b": [
            10, 20, 30, 40, 50, 60
        ]
    })


def test_median_imputation():

    result = repair_dataset(
        sample_dataframe(),
        "median"
    )

    assert result["summary"]["repaired_values"] == 1

    assert result["dataframe"]["feature_a"].iloc[2] == 4


@pytest.mark.parametrize(
    "method",
    ["knn", "iterative"]
)
def test_ml_imputation(method):

    dataframe = sample_dataframe()

    result = repair_dataset(
        dataframe,
        method
    )

    assert result["dataframe"]["feature_a"].isna().sum() == 0

    assert dataframe["feature_a"].isna().sum() == 1


def test_protected_columns():

    dataframe = sample_dataframe()

    dataframe["student_id"] = [
        1, 2, None, 4, 5, 6
    ]

    dataframe["result"] = [
        10, 20, None, 40, 50, 60
    ]

    result = repair_dataset(
        dataframe,
        "median",
        excluded_positions=[3]
    )

    assert result["dataframe"]["student_id"].isna().sum() == 1

    assert result["dataframe"]["result"].isna().sum() == 1


def test_completely_empty_column():

    dataframe = sample_dataframe()

    dataframe["empty"] = [np.nan] * 6

    result = repair_dataset(
        dataframe,
        "median"
    )

    assert result["dataframe"]["empty"].isna().sum() == 6


def test_infinity_is_not_overwritten():

    dataframe = pd.DataFrame({

        "a": [1, 2, np.inf, None],

        "b": [10, 20, 30, 40]
    })

    result = repair_dataset(
        dataframe,
        "median"
    )

    assert np.isposinf(
        result["dataframe"]["a"].iloc[2]
    )


def test_benchmark():

    report = benchmark_repairs(
        sample_dataframe()
    )

    assert report["status"] == "ok"

    assert len(report["results"]) == 3

    assert report["recommended_method"] in (
        "median",
        "knn",
        "iterative"
    )

    json.dumps(report, allow_nan=False)


def test_invalid_method():

    with pytest.raises(ValueError):

        repair_dataset(
            sample_dataframe(),
            "wrong_method"
        )