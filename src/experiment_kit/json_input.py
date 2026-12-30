"""Decode experiment documents before applying a schema or computing a lock."""

import json
import math


class JSONInputError(ValueError):
    """An otherwise readable JSON value is ambiguous or outside numeric range."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise JSONInputError("JSON object keys must be unique")
        result[key] = value
    return result


def _finite_number(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise JSONInputError("JSON numbers must be finite")
    if value == 0.0 and any(digit in "123456789" for digit in token.lower().partition("e")[0]):
        raise JSONInputError("JSON number underflows to zero")
    return value


def decode_json(text: str):
    """Preserve integers and reject duplicate keys, nonfinite values and numeric underflow to zero."""
    return json.loads(text, object_pairs_hook=_unique_object,
                      parse_float=_finite_number, parse_constant=_finite_number)
