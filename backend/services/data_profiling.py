import math

import numpy as np
import pandas as pd

from pandas.api import types as ptypes


# ==========================================
# PERCENTAGE CALCULATION
# ==========================================

def percentage(count, total):

    if total == 0:
        return None

    return round((count / total) * 100, 2)


# ==========================================
# JSON-SAFE NUMERIC VALUES
# ==========================================

def safe_number(value):

    value = float(value)

    if math.isfinite(value):
        return value

    return None


# ==========================================
# COLUMN TYPE DETECTION
# ==========================================

def detect_column_type(series):

    dtype = series.dtype

    if ptypes.is_bool_dtype(dtype):

        return "boolean"

    if ptypes.is_datetime64_any_dtype(dtype):

        return "datetime"

    if (
        ptypes.is_numeric_dtype(dtype)
        and not ptypes.is_complex_dtype(dtype)
    ):

        return "numeric"

    if (
        isinstance(dtype, pd.CategoricalDtype)
        or ptypes.is_object_dtype(dtype)
        or ptypes.is_string_dtype(dtype)
    ):

        return "categorical"

    return "other"


# ==========================================
# NUMERICAL STATISTICS
# ==========================================

def numeric_statistics(series):

    values = series.to_numpy(
        dtype=float,
        na_value=np.nan
    )

    finite = values[np.isfinite(values)]

    result = {
        "valid_numeric_count": int(finite.size),
        "non_finite_count": int(
            np.isinf(values).sum()
        ),
        "mean": None,
        "median": None,
        "min": None,
        "max": None,
        "std": None,
        "q1": None,
        "q3": None
    }

    if finite.size:

        with np.errstate(all="ignore"):

            result.update({

                "mean": safe_number(
                    finite.mean()
                ),

                "median": safe_number(
                    np.median(finite)
                ),

                "min": safe_number(
                    finite.min()
                ),

                "max": safe_number(
                    finite.max()
                ),

                "std": (
                    safe_number(finite.std(ddof=1))
                    if finite.size > 1
                    else None
                ),

                "q1": safe_number(
                    np.percentile(finite, 25)
                ),

                "q3": safe_number(
                    np.percentile(finite, 75)
                )
            })

    return result


# ==========================================
# MAIN DATA PROFILING ENGINE
# ==========================================

def profile_dataset(dataframe):

    if not isinstance(dataframe, pd.DataFrame):

        raise TypeError(
            "Expected a Pandas DataFrame"
        )

    rows, cols = dataframe.shape

    type_counts = {
        name: 0
        for name in (
            "numeric",
            "categorical",
            "boolean",
            "datetime",
            "other"
        )
    }

    columns = []

    total_missing = 0

    # Profile every column.

    for index in range(cols):

        series = dataframe.iloc[:, index]

        column_type = detect_column_type(series)

        type_counts[column_type] += 1

        missing = int(series.isna().sum())

        non_missing = rows - missing

        unique = int(
            series.nunique(dropna=True)
        )

        total_missing += missing

        column = {

            "position": index,

            "name": str(dataframe.columns[index]),

            "dtype": str(series.dtype),

            "type": column_type,

            "missing_count": missing,

            "missing_percentage": percentage(
                missing,
                rows
            ),

            "unique_count": unique,

            "unique_percentage": percentage(
                unique,
                non_missing
            ),

            "is_empty": (
                rows > 0 and missing == rows
            ),

            "is_constant": (
                non_missing > 0 and unique == 1
            )
        }

        if column_type == "numeric":

            column["statistics"] = numeric_statistics(
                series
            )

        columns.append(column)

    # Generate dataset-level report.

    return {

        "summary": {

            "rows": int(rows),

            "columns": int(cols),

            "total_cells": int(rows * cols),

            "missing_values": total_missing,

            "missing_percentage": percentage(
                total_missing,
                rows * cols
            ),

            "duplicate_rows": (
                int(dataframe.duplicated().sum())
                if cols
                else 0
            ),

            "empty_columns": sum(
                column["is_empty"]
                for column in columns
            ),

            "constant_columns": sum(
                column["is_constant"]
                for column in columns
            ),

            "memory_bytes": int(
                dataframe.memory_usage(
                    deep=True
                ).sum()
            )
        },

        "column_types": type_counts,

        "columns": columns
    }