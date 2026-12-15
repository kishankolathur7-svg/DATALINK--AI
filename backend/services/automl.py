"""Bounded, reproducible baseline modeling without training on the test split."""
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (accuracy_score, f1_score, mean_absolute_error, mean_squared_error,
                             r2_score, confusion_matrix, precision_recall_fscore_support,
                             roc_auc_score, roc_curve)
from sklearn.model_selection import train_test_split, GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


def sample_in_row_order(frame, limit=5000):
    if len(frame) <= limit:
        return frame
    positions = np.random.RandomState(42).choice(len(frame), limit, replace=False)
    return frame.iloc[np.sort(positions)]


def run_experiment(frame, target_position, task, return_estimator=False, selection_metric=None, split_strategy="automatic", group_position=None):
    if not isinstance(task, str) or task not in {"classification", "regression"}:
        raise ValueError("Choose classification or regression")
    supported_metrics = {"classification": {"accuracy", "f1_weighted"},
                         "regression": {"negative_mae", "negative_rmse"}}
    if selection_metric is None:
        selection_metric = "accuracy" if task == "classification" else "negative_mae"
    if not isinstance(selection_metric, str) or selection_metric not in supported_metrics[task]:
        raise ValueError("Invalid selection metric for the chosen task")
    if split_strategy not in ("automatic", "chronological"):
        raise ValueError("Invalid split strategy")
    if type(target_position) is not int or not 0 <= target_position < frame.shape[1]:
        raise ValueError("Invalid target column")
    if group_position is not None and (type(group_position) is not int or not 0 <= group_position < frame.shape[1] or group_position == target_position):
        raise ValueError("Choose a group column different from the target")
    if group_position is not None and split_strategy == "chronological":
        raise ValueError("Entity grouping and row-order splitting cannot be combined")
    if frame.shape[1] < 2 or frame.shape[1] > 51:
        raise ValueError("Datasets must contain between 2 and 51 columns")
    original_rows = len(frame)
    frame = sample_in_row_order(frame)
    frame = frame.copy()
    # Position-based internal names avoid duplicate-column ambiguity.
    names = [str(name) for name in frame.columns]
    frame.columns = [f"feature_{i}" for i in range(frame.shape[1])]
    target = frame.columns[target_position]
    frame = frame.loc[frame[target].notna()].copy()
    if len(frame) < 30:
        raise ValueError("At least 30 rows with a target value are required")
    y = frame.pop(target)
    if task == "regression":
        y = pd.to_numeric(y, errors="coerce").replace([np.inf, -np.inf], np.nan)
        valid = y.notna()
        frame, y = frame.loc[valid], y.loc[valid]
        if len(y) < 30 or y.nunique() < 2:
            raise ValueError("Regression requires at least 30 numeric targets and two distinct values")
    else:
        y = y.astype(str)
        if y.nunique() < 2 or y.nunique() > 20 or y.value_counts().min() < 5:
            raise ValueError("Classification requires 2 to 20 classes with at least 5 rows each")

    entity_groups = None
    if group_position is not None:
        entity_groups = frame.pop(f"feature_{group_position}")
        if entity_groups.isna().any() or entity_groups.astype(str).str.strip().eq("").any():
            raise ValueError("Group identifiers cannot be missing or empty")
        if pd.api.types.is_numeric_dtype(entity_groups) and not np.isfinite(entity_groups.to_numpy(dtype=float)).all():
            raise ValueError("Group identifiers must be finite")
    if frame.shape[1] == 0:
        raise ValueError("At least one feature besides the target and group column is required")
    # Keep exact duplicate feature vectors together unless entity grouping was requested.
    feature_groups = pd.util.hash_pandas_object(frame, index=False)
    duplicate_feature_rows = int(feature_groups.duplicated().sum())
    groups = pd.util.hash_pandas_object(entity_groups, index=False) if entity_groups is not None else feature_groups
    use_grouped_split = entity_groups is not None or bool(duplicate_feature_rows)
    split_method = ("chronological" if split_strategy == "chronological" else
                    "grouped_entity" if entity_groups is not None else
                    "grouped_feature_vectors" if duplicate_feature_rows else
                    "random_stratified" if task == "classification" else "random")
    stratify = y if task == "classification" else None
    try:
        if split_strategy == "chronological":
            train_end = int(len(frame) * .6)
            val_end = int(len(frame) * .8)
            X_train, X_val, X_test = frame.iloc[:train_end], frame.iloc[train_end:val_end], frame.iloc[val_end:]
            y_train, y_val, y_test = y.iloc[:train_end], y.iloc[train_end:val_end], y.iloc[val_end:]
            X_dev, y_dev = frame.iloc[:val_end], y.iloc[:val_end]
            if task == "classification" and any(part.nunique() != y.nunique() for part in (y_train, y_val, y_test)):
                raise ValueError("Every time-ordered split must contain every class")
        elif use_grouped_split:
            if groups.nunique() < 5:
                raise ValueError("At least five distinct feature vectors are required for grouped evaluation")
            dev_indices, test_indices = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=42).split(frame, y, groups))
            X_dev, X_test = frame.iloc[dev_indices], frame.iloc[test_indices]
            y_dev, y_test = y.iloc[dev_indices], y.iloc[test_indices]
            train_indices, val_indices = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=42).split(
                X_dev, y_dev, groups.iloc[dev_indices]))
            X_train, X_val = X_dev.iloc[train_indices], X_dev.iloc[val_indices]
            y_train, y_val = y_dev.iloc[train_indices], y_dev.iloc[val_indices]
            if task == "classification" and any(part.nunique() != y.nunique() for part in (y_train, y_val, y_test)):
                raise ValueError("Each class needs more distinct feature vectors for grouped evaluation")
        else:
            X_dev, X_test, y_dev, y_test = train_test_split(frame, y, test_size=.2, random_state=42, stratify=stratify)
            X_train, X_val, y_train, y_val = train_test_split(
                X_dev, y_dev, test_size=.25, random_state=42,
                stratify=y_dev if task == "classification" else None)
    except ValueError as error:
        if split_strategy == "chronological":
            raise ValueError("Every time-ordered split must contain every class; check dataset order and class coverage") from error
        if use_grouped_split:
            raise ValueError("Unable to create grouped train, validation and test splits; each class needs enough distinct feature vectors") from error
        raise ValueError("Not enough rows per class for train, validation and test splits") from error

    # Feature eligibility is decided only from training rows. Looking at the
    # held-out distributions here would bias validation and test evaluation.
    numeric, categorical, excluded = [], [], []
    for col in X_train.columns:
        series = X_train[col]
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            finite = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
            if finite.notna().any(): numeric.append(col)
            else: excluded.append(col)
        elif series.nunique(dropna=True) > 100 or series.notna().sum() == 0:
            excluded.append(col)
        else:
            categorical.append(col)
    features = numeric + categorical
    if not features:
        raise ValueError("No usable training features; empty and high-cardinality columns are excluded")

    def prepare_raw(source):
        result = source[features].copy()
        for col in numeric:
            result[col] = pd.to_numeric(result[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
        for col in categorical:
            result[col] = result[col].map(lambda value: str(value) if pd.notna(value) else np.nan)
        return result

    X_train, X_val, X_dev, X_test = map(prepare_raw, (X_train, X_val, X_dev, X_test))

    def pipeline(model):
        preprocessor = ColumnTransformer([
            ("numeric", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), numeric),
            ("categorical", Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                                     ("encode", OneHotEncoder(handle_unknown="ignore"))]), categorical),
        ])
        return Pipeline([("prepare", preprocessor), ("model", model)])

    if task == "classification":
        candidates = [("baseline", DummyClassifier(strategy="most_frequent")),
                      ("logistic_balanced", LogisticRegression(class_weight="balanced", max_iter=500, random_state=42)),
                      ("logistic", LogisticRegression(max_iter=500, random_state=42)),
                      ("forest_depth6", RandomForestClassifier(n_estimators=60, max_depth=6, random_state=42, n_jobs=1)),
                      ("forest_depth12", RandomForestClassifier(n_estimators=60, max_depth=12, random_state=42, n_jobs=1))]
        score = (lambda truth, predicted: accuracy_score(truth, predicted)) if selection_metric == "accuracy" else (
            lambda truth, predicted: f1_score(truth, predicted, average="weighted", zero_division=0))
    else:
        candidates = [("baseline", DummyRegressor(strategy="mean")),
                      ("ridge_alpha0.1", Ridge(alpha=.1)),
                      ("ridge_alpha10", Ridge(alpha=10)),
                      ("forest_depth6", RandomForestRegressor(n_estimators=60, max_depth=6, random_state=42, n_jobs=1)),
                      ("forest_depth12", RandomForestRegressor(n_estimators=60, max_depth=12, random_state=42, n_jobs=1))]
        score = (lambda truth, predicted: -mean_absolute_error(truth, predicted)) if selection_metric == "negative_mae" else (
            lambda truth, predicted: -np.sqrt(mean_squared_error(truth, predicted)))
    leaderboard = []
    best = None
    for name, model in candidates:
        estimator = pipeline(model)
        estimator.fit(X_train, y_train)
        value = float(score(y_val, estimator.predict(X_val)))
        leaderboard.append({"model": name, "validation_score": value})
        if best is None or value > best[0]: best = (value, name, model)
    selected = pipeline(best[2]).fit(X_dev, y_dev)
    predictions = selected.predict(X_test)
    if task == "classification":
        metrics = {"accuracy": float(accuracy_score(y_test, predictions)),
                   "f1_weighted": float(f1_score(y_test, predictions, average="weighted", zero_division=0))}
        labels = sorted(y.unique().tolist())
        precision, recall, f1, support = precision_recall_fscore_support(
            y_test, predictions, labels=labels, average=None, zero_division=0)
        evaluation = {"labels": labels, "confusion_matrix": confusion_matrix(y_test, predictions, labels=labels).tolist(),
                      "classes": [{"label": label, "precision": float(p), "recall": float(r),
                                   "f1": float(f), "support": int(s)}
                                  for label, p, r, f, s in zip(labels, precision, recall, f1, support)]}
        if len(labels) == 2:
            positive = labels[1]
            probabilities = selected.predict_proba(X_test)[:, list(selected.classes_).index(positive)]
            actual = (y_test == positive).astype(int)
            metrics["roc_auc"] = float(roc_auc_score(actual, probabilities))
            false_positive, true_positive, _ = roc_curve(actual, probabilities)
            evaluation["roc"] = {"positive_class": positive,
                                 "points": [[float(x), float(y)] for x, y in zip(false_positive, true_positive)]}
        scoring = selection_metric
    else:
        metrics = {"mae": float(mean_absolute_error(y_test, predictions)),
                   "rmse": float(np.sqrt(mean_squared_error(y_test, predictions))),
                   "r2": float(r2_score(y_test, predictions))}
        residuals = np.asarray(y_test, dtype=float) - np.asarray(predictions, dtype=float)
        evaluation = {"median_absolute_error": float(np.median(np.abs(residuals))),
                      "p95_absolute_error": float(np.quantile(np.abs(residuals), .95)),
                      "mean_residual": float(np.mean(residuals))}
        scoring = "neg_mean_absolute_error" if selection_metric == "negative_mae" else "neg_root_mean_squared_error"
    importance = permutation_importance(selected, X_test, y_test, scoring=scoring, n_repeats=3, random_state=42, n_jobs=1)
    result_importance = sorted([
        {"column": names[int(col.split("_")[1])], "position": int(col.split("_")[1]),
         "importance": float(value)} for col, value in zip(features, importance.importances_mean)
    ], key=lambda item: item["importance"], reverse=True)
    result = {"task": task, "target": names[target_position], "target_position": target_position,
            "rows_used": len(y), "sampled": original_rows > 5000,
            "split_method": split_method, "duplicate_feature_rows": duplicate_feature_rows,
            "group_column": names[group_position] if group_position is not None else None,
            "split": {"train": len(X_train), "validation": len(X_val), "test": len(X_test)},
            "selection_metric": selection_metric,
            "leaderboard": leaderboard, "selected_model": best[1], "test_metrics": metrics,
            "evaluation": evaluation,
            "importance_metric": selection_metric,
            "feature_importance": result_importance,
            "excluded_columns": [names[int(col.split("_")[1])] for col in excluded]}
    if not return_estimator:
        return result
    model_data = {"estimator": selected, "features": [
        {"name": names[int(col.split("_")[1])], "internal_name": col,
         "kind": "numeric" if col in numeric else "categorical",
         "reference": float(X_train[col].median()) if col in numeric else str(X_train[col].mode().iloc[0])}
        for col in features
    ], "task": task}
    return result, model_data


def prepare_prediction_data(frame, model_data):
    """Validate and align input columns for a previously fitted pipeline."""
    if frame.empty:
        raise ValueError("Prediction dataset must contain at least one row")
    if len(frame) > 50000:
        raise ValueError("Prediction datasets are limited to 50,000 rows")
    if not frame.columns.is_unique:
        raise ValueError("Prediction column names must be unique")
    features = model_data["features"]
    if len({feature["name"] for feature in features}) != len(features):
        raise ValueError("Model feature names are not unique")
    missing = [feature["name"] for feature in features if feature["name"] not in frame.columns]
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing[:10]))
    prepared = pd.DataFrame(index=frame.index)
    for feature in features:
        series = frame[feature["name"]]
        if feature["kind"] == "numeric":
            converted = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
            if (series.notna() & converted.isna()).any():
                raise ValueError(f"Column {feature['name']} must contain numeric values")
            prepared[feature["internal_name"]] = converted.astype(float)
        else:
            prepared[feature["internal_name"]] = series.map(lambda value: str(value) if pd.notna(value) else np.nan)
    return prepared


def predict_dataset(frame, model_data):
    """Apply a previously fitted pipeline to matching columns in a dataset."""
    return model_data["estimator"].predict(prepare_prediction_data(frame, model_data))


def explain_prediction(frame, model_data, row_number):
    """Replace one feature at a time with its training reference and compare outputs."""
    if type(row_number) is not int or not 1 <= row_number <= len(frame):
        raise ValueError("Row number is outside the dataset")
    if not all("reference" in feature for feature in model_data["features"]):
        raise ValueError("This model predates local explanations; train a new experiment")
    row = prepare_prediction_data(frame.iloc[[row_number - 1]], model_data)
    estimator = model_data["estimator"]
    prediction = estimator.predict(row)[0]
    modified = pd.concat([row] * len(model_data["features"]), ignore_index=True)
    for index, feature in enumerate(model_data["features"]):
        modified.loc[index, feature["internal_name"]] = feature["reference"]
    if model_data.get("task") == "classification":
        classes = list(estimator.classes_)
        class_index = classes.index(prediction)
        baseline = float(estimator.predict_proba(row)[0, class_index])
        changes = estimator.predict_proba(modified)[:, class_index]
        output = {"kind": "class_probability", "class_label": str(prediction), "value": baseline}
    else:
        baseline = float(prediction)
        changes = estimator.predict(modified)
        output = {"kind": "prediction", "value": baseline}
    effects = [{"column": feature["name"], "difference": float(baseline - changed)}
               for feature, changed in zip(model_data["features"], changes)]
    effects.sort(key=lambda item: abs(item["difference"]), reverse=True)
    return {"row_number": row_number, "output": output, "effects": effects,
            "method": "one_feature_replaced_with_training_reference"}
