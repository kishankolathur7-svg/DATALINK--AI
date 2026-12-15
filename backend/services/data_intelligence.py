import re

import numpy as np
import pandas as pd

from sklearn.ensemble import IsolationForest
from pandas.api import types as ptypes


# ==========================================
# SEMANTIC DATA TYPE DETECTION
# ==========================================

def infer_schema(dataframe):

    schema = []

    for index in range(dataframe.shape[1]):

        series = dataframe.iloc[:, index]

        name = str(dataframe.columns[index])

        text = series.dropna().astype(str).str.strip()

        text = text[text.ne("")]

        name_tokens = re.split(
            r"[^a-z0-9]+",
            name.lower()
        )

        semantic_type = "unknown"

        evidence = None

        if not text.empty:

            email_ratio = float(
                text.str.fullmatch(
                    r"[^@\s]+@[^@\s]+\.[^@\s]+"
                ).mean()
            )

            date_ratio = float((
                text.str.fullmatch(
                    r"\d{4}-\d{2}-\d{2}"
                )
                & pd.to_datetime(
                    text,
                    format="%Y-%m-%d",
                    errors="coerce"
                ).notna()
            ).mean())

            phone_text = text.str.replace(
                r"[\s()-]",
                "",
                regex=True
            )

            phone_ratio = float(
                phone_text.str.fullmatch(
                    r"\+?\d{7,15}"
                ).mean()
            )

            if email_ratio >= 0.8:

                semantic_type = "email"
                evidence = email_ratio

            elif (
                ("phone" in name_tokens or "mobile" in name_tokens)
                and phone_ratio >= 0.8
            ):

                semantic_type = "phone"
                evidence = phone_ratio

            elif (
                ("id" in name_tokens or "identifier" in name_tokens)
                and text.nunique() == len(text)
            ):

                semantic_type = "identifier"
                evidence = 1.0

            elif ptypes.is_bool_dtype(series.dtype):

                semantic_type = "boolean"

            elif ptypes.is_datetime64_any_dtype(series.dtype):

                semantic_type = "datetime"

            elif date_ratio >= 0.8:

                semantic_type = "date"
                evidence = date_ratio

            elif (
                ptypes.is_numeric_dtype(series.dtype)
                and not ptypes.is_complex_dtype(series.dtype)
            ):

                semantic_type = "numeric"

            else:

                numeric = pd.to_numeric(
                    text,
                    errors="coerce"
                ).to_numpy(
                    dtype=float,
                    na_value=np.nan
                )

                ratio = float(
                    np.isfinite(numeric).mean()
                )

                if ratio >= 0.8:

                    semantic_type = "numeric_text"
                    evidence = ratio

                else:

                    semantic_type = "categorical_or_text"

        schema.append({
            "position": index,
            "name": name,
            "dtype": str(series.dtype),
            "semantic_type": semantic_type,
            "match_ratio": (
                round(evidence, 4)
                if evidence is not None
                else None
            )
        })

    return schema


# ==========================================
# IQR AND Z-SCORE OUTLIER DETECTION
# ==========================================

def statistical_outliers(dataframe, schema):

    reports = []

    for column in schema:

        if column["semantic_type"] != "numeric":
            continue

        index = column["position"]

        values = dataframe.iloc[:, index].to_numpy(
            dtype=float,
            na_value=np.nan
        )

        valid = np.isfinite(values)

        positions = np.flatnonzero(valid)

        finite = values[valid]

        iqr_positions = np.array([], dtype=int)

        z_positions = np.array([], dtype=int)

        if len(finite) >= 4:

            q1, q3 = np.percentile(
                finite,
                [25, 75]
            )

            iqr = q3 - q1

            if np.isfinite(iqr) and iqr > 0:

                lower = q1 - 1.5 * iqr

                upper = q3 + 1.5 * iqr

                iqr_positions = positions[
                    (finite < lower)
                    | (finite > upper)
                ]

            std = finite.std()

            if np.isfinite(std) and std > 0:

                z_scores = (
                    finite - finite.mean()
                ) / std

                z_positions = positions[
                    np.abs(z_scores) > 3
                ]

        reports.append({
            "column": column["name"],
            "position": index,
            "valid_count": int(len(finite)),
            "iqr_count": int(len(iqr_positions)),
            "iqr_rows": iqr_positions[:25].tolist(),
            "zscore_count": int(len(z_positions)),
            "zscore_rows": z_positions[:25].tolist()
        })

    return reports


# ==========================================
# MACHINE LEARNING ANOMALY DETECTION
# ==========================================

def isolation_forest_report(
    dataframe,
    schema,
    max_rows=10000
):

    indices = [
        column["position"]
        for column in schema
        if column["semantic_type"] == "numeric"
    ]

    positions = np.arange(len(dataframe))

    # Limit processing for large datasets.

    if len(positions) > max_rows:

        positions = np.sort(
            np.random.default_rng(42).choice(
                positions,
                max_rows,
                replace=False
            )
        )

    if not indices or len(positions) < 10:

        return {
            "status": "skipped",
            "reason": (
                "Need at least 10 rows "
                "and a numeric feature"
            )
        }

    matrix = dataframe.iloc[
        positions,
        indices
    ].to_numpy(
        dtype=float,
        na_value=np.nan
    )

    matrix[~np.isfinite(matrix)] = np.nan

    # Remove columns without finite values.

    matrix = matrix[
        :,
        np.isfinite(matrix).any(axis=0)
    ]

    if matrix.shape[1] == 0:

        return {
            "status": "skipped",
            "reason": "No finite numeric features"
        }

    # Remove rows without usable numeric values.

    valid_rows = np.isfinite(matrix).any(axis=1)

    matrix = matrix[valid_rows]

    positions = positions[valid_rows]

    if len(matrix) < 10:

        return {
            "status": "skipped",
            "reason": "Fewer than 10 usable rows"
        }

    # Fill missing values for model training only.

    medians = np.nanmedian(matrix, axis=0)

    matrix = np.where(
        np.isnan(matrix),
        medians,
        matrix
    )

    # Remove constant features.

    matrix = matrix[
        :,
        np.any(matrix != matrix[0], axis=0)
    ]

    if matrix.shape[1] == 0:

        return {
            "status": "skipped",
            "reason": "No varying numeric features"
        }

    model = IsolationForest(
        n_estimators=100,
        contamination="auto",
        random_state=42,
        n_jobs=1
    )

    labels = model.fit_predict(matrix)

    anomalies = positions[labels == -1]

    return {
        "status": "ok",
        "total_rows": len(dataframe),
        "analyzed_rows": len(matrix),
        "features": matrix.shape[1],
        "anomaly_count": len(anomalies),
        "anomaly_rows": anomalies[:25].tolist()
    }


# ==========================================
# MAIN INTELLIGENCE ENGINE
# ==========================================

def analyze_intelligence(dataframe):

    schema = infer_schema(dataframe)

    return {

        "schema": schema,

        "statistical_outliers": statistical_outliers(
            dataframe,
            schema
        ),

        "ml_anomalies": isolation_forest_report(
            dataframe,
            schema
        )
    }