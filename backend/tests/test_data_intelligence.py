import json

import pandas as pd

from services.data_intelligence import (
    infer_schema,
    analyze_intelligence
)


def test_semantic_types():

    dataframe = pd.DataFrame({

        "email": [
            "a@example.com",
            "b@example.com"
        ],

        "mobile": [
            "+919876543210",
            "+919876543211"
        ],

        "student_id": [1, 2],

        "date": [
            "2025-01-01",
            "2025-02-03"
        ],

        "marks": [80, 90]
    })

    result = infer_schema(dataframe)

    assert result[0]["semantic_type"] == "email"

    assert result[1]["semantic_type"] == "phone"

    assert result[2]["semantic_type"] == "identifier"

    assert result[3]["semantic_type"] == "date"

    assert result[4]["semantic_type"] == "numeric"


def test_statistical_outliers():

    dataframe = pd.DataFrame({
        "marks": [9, 10, 11] * 20 + [1000]
    })

    result = analyze_intelligence(dataframe)

    report = result["statistical_outliers"][0]

    assert 60 in report["iqr_rows"]

    assert 60 in report["zscore_rows"]


def test_isolation_forest():

    dataframe = pd.DataFrame({
        "marks": [9, 10, 11] * 20 + [1000]
    })

    result = analyze_intelligence(dataframe)

    report = result["ml_anomalies"]

    assert report["status"] == "ok"

    assert 60 in report["anomaly_rows"]


def test_text_only_dataset():

    dataframe = pd.DataFrame({
        "name": ["Kishan", "Praveen"]
    })

    result = analyze_intelligence(dataframe)

    assert result["ml_anomalies"]["status"] == "skipped"


def test_constant_dataset():

    dataframe = pd.DataFrame({
        "marks": [80] * 20
    })

    result = analyze_intelligence(dataframe)

    assert result["ml_anomalies"]["status"] == "skipped"


def test_json_output():

    dataframe = pd.DataFrame({
        "marks": [10, 20, 30]
    })

    result = analyze_intelligence(dataframe)

    json.dumps(result, allow_nan=False)