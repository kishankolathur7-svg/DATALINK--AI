"""Non-destructive feature transformations for derived dataset versions."""
import numpy as np
import pandas as pd


def engineer_feature(frame, operation, first, second, name):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ValueError("Feature name must contain 1 to 120 characters")
    name = name.strip()
    if any(ord(char) < 32 for char in name) or name in map(str, frame.columns):
        raise ValueError("Feature name must be unique and contain no control characters")
    date_operations = {"year", "month", "day", "weekday"}
    unary_operations = date_operations | {"log1p"}
    if not isinstance(operation, str) or operation not in {"add", "subtract", "multiply", "divide", "log1p"} | date_operations:
        raise ValueError("Unknown transformation")
    if type(first) is not int or not 0 <= first < frame.shape[1]:
        raise ValueError("Invalid first column")
    if operation not in unary_operations and (type(second) is not int or not 0 <= second < frame.shape[1]):
        raise ValueError("Invalid second column")
    left = frame.iloc[:, first]
    if operation in date_operations:
        if pd.api.types.is_numeric_dtype(left):
            raise ValueError("Date extraction requires a date or text column")
        dates = pd.to_datetime(left, errors="coerce", utc=True)
        result = {"year": lambda: dates.dt.year, "month": lambda: dates.dt.month,
                  "day": lambda: dates.dt.day, "weekday": lambda: dates.dt.dayofweek}[operation]()
    else:
        if not pd.api.types.is_numeric_dtype(left) or pd.api.types.is_bool_dtype(left):
            raise ValueError("Selected columns must be numeric")
        left = pd.to_numeric(left, errors="coerce").replace([np.inf, -np.inf], np.nan)
        if operation == "log1p":
            result = np.log1p(left.where(left > -1))
        else:
            right = frame.iloc[:, second]
            if not pd.api.types.is_numeric_dtype(right) or pd.api.types.is_bool_dtype(right):
                raise ValueError("Selected columns must be numeric")
            right = pd.to_numeric(right, errors="coerce").replace([np.inf, -np.inf], np.nan)
            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                result = {"add": lambda: left + right, "subtract": lambda: left - right,
                          "multiply": lambda: left * right,
                          "divide": lambda: left / right.where(right != 0)}[operation]()
    derived = frame.copy()
    derived[name] = result.replace([np.inf, -np.inf], np.nan)
    return derived, {"operation": operation, "first": first, "second": None if operation in unary_operations else second,
                     "name": name, "missing": int(derived[name].isna().sum())}
