"""Safe schema changes that produce a separate derived dataset."""
import pandas as pd


def structure_dataset(frame, operation, position, name=None):
    if not isinstance(operation, str) or operation not in {"rename", "drop", "to_numeric", "reorder"}:
        raise ValueError("Unknown structuring operation")
    if type(position) is not int or not 0 <= position < frame.shape[1]:
        raise ValueError("Invalid column")
    old_name = str(frame.columns[position])
    result = frame.copy()
    details = {"operation": "structure_" + operation, "column": old_name, "position": position}
    if operation == "rename":
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise ValueError("Column name must contain 1 to 120 characters")
        name = name.strip()
        if any(ord(char) < 32 for char in name):
            raise ValueError("Column name contains control characters")
        if any(str(label) == name for i, label in enumerate(frame.columns) if i != position):
            raise ValueError("Column name must be unique")
        labels = list(result.columns)
        labels[position] = name
        result.columns = labels
        details["name"] = name
    elif operation == "drop":
        if frame.shape[1] <= 1:
            raise ValueError("A dataset must retain at least one column")
        result = result.iloc[:, [i for i in range(frame.shape[1]) if i != position]].copy()
    elif operation == "reorder":
        if type(name) is not int or not 0 <= name < frame.shape[1]:
            raise ValueError("Invalid destination position")
        if name == position:
            raise ValueError("Choose a different destination position")
        order = list(range(frame.shape[1]))
        order.insert(name, order.pop(position))
        result = result.iloc[:, order].copy()
        details["destination"] = name
    else:
        original = frame.iloc[:, position]
        converted = pd.to_numeric(original, errors="coerce")
        details["newly_missing"] = int((original.notna() & converted.isna()).sum())
        result.isetitem(position, converted)
    return result, details
