from pathlib import Path

import numpy as np
import pandas as pd


def clean_missing_values(
    dataframe,
    strategy,
    custom_value=None
):

    cleaned = dataframe.copy(deep=True)

    original_rows = len(cleaned)

    original_missing = int(
        cleaned.isna().sum().sum()
    )

    if strategy in ("mean", "median"):

        numeric_columns = cleaned.select_dtypes(
            include="number"
        ).columns

        for column in numeric_columns:

            series = cleaned[column]

            value = (
                series.mean()
                if strategy == "mean"
                else series.median()
            )

            if pd.notna(value):

                if pd.api.types.is_integer_dtype(series.dtype):
                    series = series.astype(float)

                cleaned[column] = series.fillna(value)

    elif strategy == "mode":

        for column in cleaned.columns:

            modes = cleaned[column].mode(dropna=True)

            if not modes.empty:

                cleaned[column] = cleaned[column].fillna(
                    modes.iloc[0]
                )

    elif strategy == "custom":

        if custom_value is None:

            raise ValueError(
                "Custom value is required"
            )

        cleaned = cleaned.fillna(custom_value)

    elif strategy == "drop_rows":

        cleaned = cleaned.dropna().reset_index(drop=True)

    else:

        raise ValueError(
            "Invalid missing-value strategy"
        )

    final_rows = len(cleaned)

    final_missing = int(
        cleaned.isna().sum().sum()
    )

    return {
        "dataframe": cleaned,
        "summary": {
            "strategy": strategy,
            "original_rows": original_rows,
            "final_rows": final_rows,
            "removed_rows": original_rows - final_rows,
            "original_missing": original_missing,
            "remaining_missing": final_missing,
            "fixed_missing": original_missing - final_missing
        }
    }


def clean_duplicate_rows(dataframe):

    cleaned = dataframe.drop_duplicates(
        keep="first"
    ).reset_index(drop=True).copy()

    return {
        "dataframe": cleaned,
        "summary": {
            "original_rows": len(dataframe),
            "final_rows": len(cleaned),
            "duplicates_removed": (
                len(dataframe) - len(cleaned)
            )
        }
    }


def find_empty_columns(dataframe):

    result = []

    total_rows = len(dataframe)

    for index, column in enumerate(dataframe.columns):

        missing = int(
            dataframe.iloc[:, index].isna().sum()
        )

        if missing == total_rows:

            result.append({
                "name": str(column),
                "missing": missing,
                "percentage": 100.0
            })

    return result


def clean_empty_columns(dataframe):

    empty_mask = dataframe.isna().all(axis=0)

    removed_columns = dataframe.columns[
        empty_mask.to_numpy()
    ].tolist()

    cleaned = dataframe.iloc[
        :, ~empty_mask.to_numpy()
    ].copy()

    return {
        "dataframe": cleaned,
        "summary": {
            "original_columns": len(dataframe.columns),
            "final_columns": len(cleaned.columns),
            "empty_columns_found": len(removed_columns),
            "columns_removed": len(removed_columns),
            "removed_column_names": [
                str(column)
                for column in removed_columns
            ]
        }
    }


def trim_text_whitespace(dataframe):
    cleaned = dataframe.copy(deep=True)
    changed = 0
    for position in range(cleaned.shape[1]):
        series = cleaned.iloc[:, position]
        if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
            continue
        trimmed = series.map(lambda value: value.strip() if isinstance(value, str) else value)
        changed += int((series.notna() & (series != trimmed)).sum())
        cleaned.isetitem(position, trimmed)
    return {"dataframe": cleaned, "summary": {"method": "trim_whitespace", "changed_cells": changed}}


def replace_missing_token(dataframe, position, token):
    """Convert an explicitly chosen literal text value to missing in one column."""
    if type(position) is not int or not 0 <= position < dataframe.shape[1]:
        raise ValueError("Invalid column")
    if not isinstance(token, str) or not token or len(token) > 120:
        raise ValueError("Missing-value text must contain 1 to 120 characters")
    cleaned = dataframe.copy(deep=True)
    series = cleaned.iloc[:, position]
    if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
        raise ValueError("Choose a text column")
    matches = series.map(lambda value: isinstance(value, str) and value == token)
    changed = int(matches.sum())
    cleaned.isetitem(position, series.mask(matches))
    return {"dataframe": cleaned, "summary": {"method": "replace_missing_token",
            "column": str(dataframe.columns[position]), "position": position,
            "token": token, "changed_cells": changed}}


def clip_iqr_outliers(dataframe):
    cleaned = dataframe.copy(deep=True)
    columns = []
    for position in range(cleaned.shape[1]):
        series = cleaned.iloc[:, position]
        if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
            continue
        numeric = pd.to_numeric(series, errors="coerce").astype(float)
        finite = numeric.notna() & np.isfinite(numeric)
        values = numeric[finite]
        if values.empty:
            continue
        q1, q3 = values.quantile(.25), values.quantile(.75)
        spread = q3 - q1
        lower, upper = q1 - 1.5 * spread, q3 + 1.5 * spread
        if not np.isfinite(lower) or not np.isfinite(upper):
            continue
        clipped = numeric.clip(lower=lower, upper=upper).where(finite, numeric)
        changed = int((finite & (numeric != clipped)).sum())
        cleaned.isetitem(position, clipped)
        columns.append({"name": str(cleaned.columns[position]), "position": position,
                        "lower": float(lower), "upper": float(upper), "changed_cells": changed})
    return {"dataframe": cleaned, "summary": {"method": "clip_iqr", "columns": columns,
            "changed_cells": sum(item["changed_cells"] for item in columns)}}


def save_cleaned_dataset(
    dataframe,
    original_name,
    output_folder,
    suffix="cleaned"
):

    output_folder = Path(output_folder)

    output_folder.mkdir(
        parents=True,
        exist_ok=True
    )

    base_name = Path(original_name).stem

    counter = 0

    while True:

        filename = (
            f"{base_name}_{suffix}.csv"
            if counter == 0
            else f"{base_name}_{suffix}_{counter}.csv"
        )

        output_path = output_folder / filename

        try:

            with output_path.open(
                "x",
                encoding="utf-8",
                newline=""
            ) as file:

                dataframe.to_csv(
                    file,
                    index=False
                )

            break

        except FileExistsError:

            counter += 1

    return {
        "filename": filename,
        "path": str(output_path)
    }
