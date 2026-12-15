import math
import numpy as np
import pandas as pd
from services.exploratory import column_distribution, describe_dataset


def test_numeric_distribution_handles_large_constant_and_extreme_ranges():
    constant = column_distribution(pd.DataFrame({"value": [1e300, 1e300]}), 0)
    assert constant["bins"] == [{"lower": 1e300, "upper": 1e300, "count": 2}]
    assert constant["box"]["median"] == 1e300
    extreme = column_distribution(pd.DataFrame({"value": [-1e308, 1e308, np.inf, np.nan]}), 0)
    assert sum(item["count"] for item in extreme["bins"]) == 2
    assert extreme["missing"] == 1
    assert extreme["excluded_nonfinite"] == 1
    assert all(math.isfinite(item[key]) for item in extreme["bins"] for key in ("lower", "upper"))
    assert all(math.isfinite(extreme["box"][key]) for key in ("q1", "median", "q3", "lower_whisker", "upper_whisker"))


def test_exploration_flags_nonfinite_outliers_and_possible_identifiers():
    frame = pd.DataFrame({
        "id": [f"row-{i}" for i in range(30)],
        "score": [1.0] * 28 + [100.0, np.inf],
    })
    report = describe_dataset(frame)
    assert report["columns"][1]["excluded_nonfinite"] == 1
    assert report["columns"][1]["iqr_outliers"] == 1
    assert {finding["type"] for finding in report["findings"]} >= {
        "nonfinite", "iqr_outliers", "high_cardinality"
    }
    assert math.isfinite(report["columns"][1]["mean"])
