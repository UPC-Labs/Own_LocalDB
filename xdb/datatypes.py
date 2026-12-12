"""Type guessing shared by the exporters and importers."""
import re


class _Missing:
    """Marks a field a record does not have (different from an explicit null)."""
    def __repr__(self):
        return "MISSING"


MISSING = _Missing()

_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?$")


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def infer_type(values):
    """Guess one column type from its values: INT, FLOAT, BOOL, JSON or TEXT."""
    seen = [v for v in values if v is not None]
    if not seen:
        return "TEXT"
    if all(isinstance(v, bool) for v in seen):
        return "BOOL"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in seen):
        return "INT"
    if all(is_number(v) for v in seen):
        return "FLOAT"
    if all(isinstance(v, (dict, list)) for v in seen):
        return "JSON"
    return "TEXT"


def looks_like_timestamps(values):
    seen = [v for v in values if v is not None]
    return bool(seen) and all(isinstance(v, str) and _TIMESTAMP_RE.match(v) for v in seen)


def text_to_number(text):
    """'12' -> 12, '1.5' -> 1.5, anything else -> None."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value and value not in (float("inf"), float("-inf")) else None
