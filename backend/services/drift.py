"""Compare distribution changes between two datasets using bounded samples."""
import pandas as pd
from scipy.stats import ks_2samp


def compare_datasets(reference, current):
    original_sizes = (len(reference), len(current))
    if not original_sizes[0] or not original_sizes[1]:
        raise ValueError("Both datasets need at least one row")
    if reference.shape[1] > 100 or current.shape[1] > 100:
        raise ValueError("Drift comparison supports up to 100 columns per dataset")
    reference = reference.sample(min(len(reference), 10000), random_state=42)
    current = current.sample(min(len(current), 10000), random_state=42)
    if not reference.columns.is_unique or not current.columns.is_unique:
        raise ValueError("Column names must be unique for drift comparison")
    results = []
    for name in reference.columns.intersection(current.columns, sort=False):
        left, right = reference[name], current[name]
        left_numeric = pd.api.types.is_numeric_dtype(left) and not pd.api.types.is_bool_dtype(left)
        right_numeric = pd.api.types.is_numeric_dtype(right) and not pd.api.types.is_bool_dtype(right)
        record = {"column": str(name), "reference_missing_rate": float(left.isna().mean()),
                  "current_missing_rate": float(right.isna().mean())}
        if left_numeric != right_numeric:
            record.update({"kind": "type_mismatch"})
        elif left_numeric:
            a = pd.to_numeric(left, errors="coerce").dropna()
            b = pd.to_numeric(right, errors="coerce").dropna()
            a = a[~a.isin([float('inf'), float('-inf')])]
            b = b[~b.isin([float('inf'), float('-inf')])]
            if len(a) and len(b):
                record.update({"kind": "numeric", "ks_statistic": float(ks_2samp(a, b).statistic),
                               "reference_observations": len(a), "current_observations": len(b)})
            else:
                record.update({"kind": "insufficient_data"})
        else:
            a, b = left.dropna().astype(str), right.dropna().astype(str)
            if len(a) and len(b):
                p, q = a.value_counts(normalize=True), b.value_counts(normalize=True)
                categories = p.index.union(q.index)
                distance = (p.reindex(categories, fill_value=0) - q.reindex(categories, fill_value=0)).abs().sum() / 2
                record.update({"kind": "categorical", "total_variation": float(distance),
                               "reference_observations": len(a), "current_observations": len(b)})
            else:
                record.update({"kind": "insufficient_data"})
        results.append(record)
    return {"reference_rows": original_sizes[0], "current_rows": original_sizes[1],
            "reference_sampled_rows": len(reference), "current_sampled_rows": len(current), "columns": results,
            "reference_only": [str(name) for name in reference.columns if name not in current.columns],
            "current_only": [str(name) for name in current.columns if name not in reference.columns]}
