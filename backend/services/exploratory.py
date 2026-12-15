"""Descriptive statistics calculated from the uploaded dataset."""
import numpy as np
import pandas as pd


def describe_dataset(frame):
    columns = []
    findings = []
    for position in range(len(frame.columns)):
        series = frame.iloc[:, position]
        present = series.dropna()
        item = {
            "position": position, "name": str(frame.columns[position]),
            "dtype": str(series.dtype), "missing": int(series.isna().sum()),
            "unique": int(series.nunique(dropna=True)),
        }
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            numeric = pd.to_numeric(present, errors="coerce")
            numeric = numeric.replace([np.inf, -np.inf], np.nan).dropna()
            item["excluded_nonfinite"] = int(len(present) - len(numeric))
            item.update({"kind": "numeric", "mean": numeric.mean(),
                         "median": numeric.median(), "variance": numeric.var(),
                         "standard_deviation": numeric.std(), "minimum": numeric.min(),
                         "maximum": numeric.max(), "q25": numeric.quantile(.25),
                         "q75": numeric.quantile(.75), "skewness": numeric.skew(),
                         "kurtosis": numeric.kurt()})
            item["iqr_outliers"] = 0
            if len(numeric) >= 10:
                q1, q3 = item["q25"], item["q75"]
                with np.errstate(over="ignore", invalid="ignore"):
                    spread = q3 - q1
                    lower_fence, upper_fence = q1 - 1.5 * spread, q3 + 1.5 * spread
                if np.isfinite(lower_fence) and np.isfinite(upper_fence):
                    item["iqr_outliers"] = int(((numeric < lower_fence) | (numeric > upper_fence)).sum())
        else:
            counts = present.astype(str).value_counts().head(10)
            item.update({"kind": "categorical", "frequencies": [
                {"value": str(value), "count": int(count)} for value, count in counts.items()
            ]})
        modes = present.mode().head(3)
        item["modes"] = modes.tolist()
        columns.append(item)
    duplicates = int(frame.duplicated().sum())
    missing = sum(column["missing"] for column in columns)
    if missing:
        findings.append({"type": "missing", "message": f"{missing} cells are missing; review missingness before choosing a treatment."})
    nonfinite = sum(column.get("excluded_nonfinite", 0) for column in columns)
    if nonfinite:
        findings.append({"type": "nonfinite", "message": f"{nonfinite} numeric values are infinite or invalid and were excluded from finite statistics."})
    if duplicates:
        findings.append({"type": "duplicates", "message": f"{duplicates} rows repeat an earlier row; confirm whether repetition is expected."})
    if len(frame):
        high_missing = [column["name"] for column in columns if column["missing"] / len(frame) >= .5]
        if high_missing:
            suffix = f" and {len(high_missing) - 5} more" if len(high_missing) > 5 else ""
            findings.append({"type": "high_missing", "message": "At least half of values are missing in: " + ", ".join(high_missing[:5]) + suffix + "."})
        constant = [column["name"] for column in columns if column["unique"] == 1]
        if constant:
            suffix = f" and {len(constant) - 5} more" if len(constant) > 5 else ""
            findings.append({"type": "constant", "message": "Only one non-missing value is present in: " + ", ".join(constant[:5]) + suffix + "."})
        likely_ids = [column["name"] for column in columns if column["kind"] == "categorical"
                      and len(frame) >= 20 and column["unique"] >= 20
                      and column["unique"] / max(1, len(frame) - column["missing"]) >= .95]
        if likely_ids:
            suffix = f" and {len(likely_ids) - 5} more" if len(likely_ids) > 5 else ""
            findings.append({"type": "high_cardinality", "message": "Possible identifiers or high-cardinality categories: " + ", ".join(likely_ids[:5]) + suffix + ". Check before encoding for modeling."})
        outliers = [(column["name"], column["iqr_outliers"]) for column in columns
                    if column.get("iqr_outliers", 0)]
        if outliers:
            details = ", ".join(f"{name} ({count})" for name, count in outliers[:5])
            suffix = f" and {len(outliers) - 5} more" if len(outliers) > 5 else ""
            findings.append({"type": "iqr_outliers", "message": "Values outside 1.5×IQR fences: " + details + suffix + ". Review before removing or clipping."})
    if not len(frame) or not len(frame.columns):
        findings.append({"type": "empty", "message": "The dataset has no rows or columns; these checks cannot establish data quality."})
    elif not findings:
        findings.append({"type": "summary", "message": "These checks found no missing cells, exact duplicate rows or constant columns."})
    return {"rows": len(frame), "columns": columns, "findings": findings,
            "duplicate_rows": duplicates, "sampled": False}


def column_distribution(frame, position, bins=10):
    """Return bounded, aggregate chart data without exposing individual rows."""
    if not 0 <= position < frame.shape[1]:
        raise ValueError("Invalid column")
    series = frame.iloc[:, position]
    result = {"name": str(frame.columns[position]), "missing": int(series.isna().sum())}
    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float, na_value=np.nan)
        values = values[np.isfinite(values)]
        result.update({"kind": "numeric", "excluded_nonfinite": int(series.notna().sum() - len(values))})
        if not len(values):
            result["bins"] = []
            result["box"] = None
            return result
        lower, upper = float(values.min()), float(values.max())
        if lower == upper:
            result["bins"] = [{"lower": lower, "upper": upper, "count": len(values)}]
            result["box"] = {"q1": lower, "median": lower, "q3": lower,
                             "lower_whisker": lower, "upper_whisker": lower,
                             "outlier_count": 0, "observations": len(values)}
            return result
        # Normalize before histogramming: raw ranges can overflow or be too
        # narrow relative to their magnitude for NumPy to construct bin edges.
        with np.errstate(over="ignore", invalid="ignore"):
            span = upper - lower
            if np.isfinite(span):
                normalized = (values - lower) / span
                quantiles = np.quantile(values, [.25, .5, .75])
            else:
                normalized = (values / 2 - lower / 2) / (upper / 2 - lower / 2)
                magnitude = max(abs(lower), abs(upper))
                quantiles = np.quantile(values / magnitude, [.25, .5, .75]) * magnitude
        counts, _ = np.histogram(np.clip(normalized, 0, 1), bins=np.linspace(0, 1, bins + 1))
        fractions = np.linspace(0, 1, bins + 1)
        edges = [lower * (1 - fraction) + upper * fraction for fraction in fractions]
        result["bins"] = [
            {"lower": float(edges[i]), "upper": float(edges[i + 1]), "count": int(count)}
            for i, count in enumerate(counts)
        ]
        q1, median, q3 = quantiles
        with np.errstate(over="ignore", invalid="ignore"):
            spread = q3 - q1
            lower_fence, upper_fence = q1 - 1.5 * spread, q3 + 1.5 * spread
        inside = values[(values >= lower_fence) & (values <= upper_fence)]
        result["box"] = {"q1": float(q1), "median": float(median), "q3": float(q3),
                         "lower_whisker": float(inside.min()), "upper_whisker": float(inside.max()),
                         "outlier_count": int(len(values) - len(inside)), "observations": int(len(values))}
    else:
        counts = series.dropna().astype(str).value_counts()
        top = counts.head(10)
        result.update({"kind": "categorical", "values": [
            {"label": str(label), "count": int(count)} for label, count in top.items()
        ], "other_count": int(counts.iloc[10:].sum())})
    return result


def scatter_data(frame, x_position, y_position, limit=1000):
    """Return a reproducible bounded sample of finite numeric pairs."""
    for position in (x_position, y_position):
        if type(position) is not int or not 0 <= position < frame.shape[1]:
            raise ValueError("Invalid column")
        series = frame.iloc[:, position]
        if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
            raise ValueError("Both columns must be numeric")
    values = pd.DataFrame({
        "x": pd.to_numeric(frame.iloc[:, x_position], errors="coerce"),
        "y": pd.to_numeric(frame.iloc[:, y_position], errors="coerce")
    }).replace([np.inf, -np.inf], np.nan).dropna()
    total = len(values)
    if total > limit:
        values = values.sample(limit, random_state=42).sort_index()
    return {"x_name": str(frame.columns[x_position]), "y_name": str(frame.columns[y_position]),
            "total_pairs": total, "displayed_pairs": len(values),
            "points": [[float(x), float(y)] for x, y in values.itertuples(index=False, name=None)]}
