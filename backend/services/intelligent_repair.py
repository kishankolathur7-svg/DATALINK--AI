import re

import numpy as np
import pandas as pd

from sklearn.impute import KNNImputer

try:
    from sklearn.impute import IterativeImputer

except ImportError:
    from sklearn.experimental import enable_iterative_imputer
    from sklearn.impute import IterativeImputer


METHODS = ("median", "knn", "iterative")

PROTECTED_WORDS = {
    "id", "identifier", "phone", "mobile",
    "postal", "zip", "pincode", "account",
    "code", "target", "label"
}


# ==========================================
# PREPARE NUMERIC FEATURES
# ==========================================

def prepare_matrix(dataframe, excluded_positions=()):

    if not isinstance(dataframe, pd.DataFrame):

        raise TypeError(
            "Expected a Pandas DataFrame"
        )

    excluded = set(excluded_positions)

    if any(
        type(i) is not int
        or not 0 <= i < dataframe.shape[1]
        for i in excluded
    ):

        raise ValueError(
            "Invalid excluded column position"
        )

    positions = []
    arrays = []

    for i in range(dataframe.shape[1]):

        series = dataframe.iloc[:, i]

        name = str(dataframe.columns[i])

        tokens = set(
            re.split(r"[^a-z0-9]+", name.lower())
        )

        if i in excluded or tokens & PROTECTED_WORDS:
            continue

        if (
            not pd.api.types.is_numeric_dtype(series)
            or pd.api.types.is_bool_dtype(series)
            or pd.api.types.is_complex_dtype(series)
        ):
            continue

        values = series.to_numpy(
            dtype=float,
            na_value=np.nan,
            copy=True
        )

        values[~np.isfinite(values)] = np.nan

        observed = values[np.isfinite(values)]

        if (
            len(observed) < 2
            or np.any(np.abs(observed) > 2**53)
        ):
            continue

        arrays.append(values)

        positions.append(i)

    matrix = (
        np.column_stack(arrays)
        if arrays
        else np.empty((len(dataframe), 0))
    )

    return positions, matrix


# ==========================================
# IMPUTATION ALGORITHMS
# ==========================================

def estimate(matrix, method):

    if method not in METHODS:

        raise ValueError(
            "Unsupported repair method"
        )

    if matrix.shape[1] == 0:

        return matrix.copy()

    center = np.nanmedian(matrix, axis=0)

    if method == "median":

        return np.where(
            np.isnan(matrix),
            center,
            matrix
        )

    if len(matrix) > 5000 or matrix.shape[1] > 20:

        raise ValueError(
            "ML repair supports up to 5000 rows "
            "and 20 eligible numeric columns"
        )

    if matrix.shape[1] < 2:

        raise ValueError(
            "ML repair requires at least "
            "two eligible numeric columns"
        )

    # Feature scaling.

    scale = np.nanstd(matrix, axis=0)

    scale = np.where(
        scale > 0,
        scale,
        1.0
    )

    scaled = (matrix - center) / scale

    if method == "knn":

        model = KNNImputer(
            n_neighbors=min(5, len(matrix)),
            weights="distance"
        )

    else:

        model = IterativeImputer(
            max_iter=10,
            initial_strategy="median",
            random_state=42
        )

    predictions = model.fit_transform(scaled)

    return predictions * scale + center


# ==========================================
# REPAIR THE DATASET
# ==========================================

def repair_dataset(
    dataframe,
    method="median",
    excluded_positions=()
):

    if method not in METHODS:

        raise ValueError(
            "Unsupported repair method"
        )

    positions, matrix = prepare_matrix(
        dataframe,
        excluded_positions
    )

    repaired = dataframe.copy(deep=True)

    report = []

    before = int(
        dataframe.isna().sum().sum()
    )

    if positions:

        predictions = estimate(
            matrix,
            method
        )

        for j, i in enumerate(positions):

            original = dataframe.iloc[:, i]

            mask = (
                original.isna().to_numpy()
                & np.isfinite(predictions[:, j])
            )

            if mask.any():

                values = original.to_numpy(
                    dtype=float,
                    na_value=np.nan,
                    copy=True
                )

                values[mask] = predictions[mask, j]

                repaired.isetitem(i, values)

                report.append({
                    "position": i,
                    "column": str(dataframe.columns[i]),
                    "repaired_values": int(mask.sum())
                })

    after = int(
        repaired.isna().sum().sum()
    )

    return {

        "dataframe": repaired,

        "summary": {

            "method": method,

            "missing_before": before,

            "missing_after": after,

            "repaired_values": before - after,

            "eligible_columns": positions,

            "columns": report
        }
    }


# ==========================================
# AUTOMATIC ALGORITHM COMPARISON
# ==========================================

def benchmark_repairs(
    dataframe,
    excluded_positions=(),
    seed=42
):

    rng = np.random.default_rng(seed)

    positions, matrix = prepare_matrix(
        dataframe,
        excluded_positions
    )

    matrix = matrix[:, :20]

    positions = positions[:20]

    # Sample large datasets for benchmarking.

    if len(matrix) > 1500:

        sample = np.sort(
            rng.choice(
                len(matrix),
                1500,
                replace=False
            )
        )

        matrix = matrix[sample]

    usable = np.isfinite(matrix).sum(axis=0) >= 5

    matrix = matrix[:, usable]

    positions = [
        p
        for p, keep in zip(positions, usable)
        if keep
    ]

    holdout = np.zeros(
        matrix.shape,
        dtype=bool
    )

    # Temporarily hide observed values.

    for j in range(matrix.shape[1]):

        observed = np.flatnonzero(
            np.isfinite(matrix[:, j])
        )

        count = min(
            len(observed) - 2,
            max(
                1,
                int(round(0.15 * len(observed)))
            )
        )

        selected = rng.choice(
            observed,
            count,
            replace=False
        )

        holdout[selected, j] = True

    if not holdout.any():

        return {
            "status": "skipped",
            "reason": "Not enough observed numeric values",
            "results": [],
            "recommended_method": None
        }

    masked = matrix.copy()

    masked[holdout] = np.nan

    # Calculate scales without using hidden values.

    scale = np.nanstd(masked, axis=0)

    scale = np.where(
        scale > 0,
        scale,
        1.0
    )

    results = []

    for method in METHODS:

        if method != "median" and len(positions) < 2:
            continue

        predicted = estimate(
            masked,
            method
        )

        error = (
            (predicted - matrix) / scale
        )[holdout]

        if not np.isfinite(error).all():
            continue

        results.append({

            "method": method,

            "normalized_mae": float(
                np.mean(np.abs(error))
            ),

            "normalized_rmse": float(
                np.sqrt(np.mean(error ** 2))
            )
        })

    results.sort(
        key=lambda item: item["normalized_mae"]
    )

    return {

        "status": "ok" if results else "skipped",

        "rows_analyzed": len(matrix),

        "columns_analyzed": positions,

        "masked_values": int(holdout.sum()),

        "results": results,

        "recommended_method": (
            results[0]["method"]
            if results
            else None
        )
    }