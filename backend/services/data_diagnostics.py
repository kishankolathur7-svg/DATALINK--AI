import itertools

import numpy as np
import pandas as pd

from services.data_profiling import profile_dataset
from services.data_intelligence import analyze_intelligence


# ==========================================
# CORRELATION ANALYSIS
# ==========================================

def correlation_report(dataframe, schema):

    indices = [
        column["position"]
        for column in schema
        if column["semantic_type"] == "numeric"
    ]

    selected = indices[:30]

    matrix = dataframe.iloc[:, selected].astype(float)

    matrix = matrix.replace(
        [np.inf, -np.inf],
        np.nan
    )

    correlation = matrix.corr(min_periods=5)

    pairs = []

    for a, b in itertools.combinations(
        range(len(selected)),
        2
    ):

        value = correlation.iloc[a, b]

        if np.isfinite(value):

            pairs.append({
                "left": str(
                    dataframe.columns[selected[a]]
                ),
                "right": str(
                    dataframe.columns[selected[b]]
                ),
                "correlation": round(float(value), 4),
                "observations": int((
                    matrix.iloc[:, a].notna()
                    & matrix.iloc[:, b].notna()
                ).sum())
            })

    pairs.sort(
        key=lambda pair: abs(pair["correlation"]),
        reverse=True
    )

    return {
        "numeric_columns": len(indices),
        "columns_analyzed": len(selected),
        "pairs_found": len(pairs),
        "pairs": pairs[:20]
    }


# ==========================================
# DATA QUALITY SCORING
# ==========================================

def quality_report(profile):

    summary = profile["summary"]

    cells = summary["total_cells"]

    rows = summary["rows"]

    if not cells or not rows:

        return {
            "score": None,
            "components": {}
        }

    inf_count = sum(
        column.get("statistics", {}).get(
            "non_finite_count", 0
        )
        for column in profile["columns"]
    )

    completeness = 100 * (
        1 - summary["missing_values"] / cells
    )

    row_uniqueness = 100 * (
        1 - summary["duplicate_rows"] / rows
    )

    finite_check = 100 * (
        1 - inf_count / cells
    )

    score = (
        0.5 * completeness
        + 0.3 * row_uniqueness
        + 0.2 * finite_check
    )

    return {
        "score": round(score, 2),
        "components": {
            "completeness": round(completeness, 2),
            "row_uniqueness": round(row_uniqueness, 2),
            "finite_value_check": round(finite_check, 2)
        }
    }


# ==========================================
# POTENTIAL DATA LEAKAGE DETECTION
# ==========================================

def leakage_report(dataframe, target_index=None):

    if target_index is None:

        return {
            "status": "target_required",
            "warnings": []
        }

    if not 0 <= target_index < dataframe.shape[1]:

        raise ValueError(
            "Invalid target column position"
        )

    target = dataframe.iloc[:, target_index]

    warnings = []

    for index in range(dataframe.shape[1]):

        if index == target_index:
            continue

        feature = dataframe.iloc[:, index]

        valid = feature.notna() & target.notna()

        a = feature[valid]
        b = target[valid]

        if len(a) < 10 or b.nunique() < 2:
            continue

        reason = None
        score = None

        if a.astype(str).eq(b.astype(str)).all():

            reason = "Exact match with target"
            score = 1.0

        elif (
            pd.api.types.is_numeric_dtype(a)
            and pd.api.types.is_numeric_dtype(b)
            and not pd.api.types.is_complex_dtype(a)
            and not pd.api.types.is_complex_dtype(b)
        ):

            x = a.to_numpy(
                dtype=float,
                na_value=np.nan
            )

            y = b.to_numpy(
                dtype=float,
                na_value=np.nan
            )

            finite = (
                np.isfinite(x)
                & np.isfinite(y)
            )

            if (
                finite.sum() >= 10
                and np.std(x[finite]) > 0
                and np.std(y[finite]) > 0
            ):

                value = float(
                    np.corrcoef(
                        x[finite],
                        y[finite]
                    )[0, 1]
                )

                if np.isfinite(value) and abs(value) >= 0.98:

                    reason = (
                        "Near-perfect numerical "
                        "correlation with target"
                    )

                    score = round(abs(value), 4)

        if reason:

            warnings.append({
                "column": str(dataframe.columns[index]),
                "position": index,
                "reason": reason,
                "strength": score
            })

    return {
        "status": "ok",
        "target": str(dataframe.columns[target_index]),
        "warnings": warnings
    }


# ==========================================
# COMPLETE DIAGNOSTICS PIPELINE
# ==========================================

def build_diagnostics(dataframe, target_index=None):

    profile = profile_dataset(dataframe)

    intelligence = analyze_intelligence(dataframe)

    return {

        "profile": profile,

        "intelligence": intelligence,

        "correlations": correlation_report(
            dataframe,
            intelligence["schema"]
        ),

        "quality": quality_report(profile),

        "leakage": leakage_report(
            dataframe,
            target_index
        )
    }