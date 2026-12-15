from pathlib import Path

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