import math
import re
import time

from app import errors
from app.errors import RedisError

INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1

_INT_PATTERN = re.compile(rb"-?\d+")
_FLOAT_PATTERN = re.compile(
    rb"[+-]?(inf(inity)?|\d+\.?\d*(e[+-]?\d+)?|\.\d+(e[+-]?\d+)?)", re.IGNORECASE
)


def parse_int(raw, message=errors.NOT_INTEGER):
    if not _INT_PATTERN.fullmatch(raw):
        raise RedisError(message)
    value = int(raw)
    if not INT64_MIN <= value <= INT64_MAX:
        raise RedisError(message)
    return value


def parse_float(raw, message=errors.NOT_FLOAT):
    if not _FLOAT_PATTERN.fullmatch(raw):
        raise RedisError(message)
    return float(raw)


def format_float(value):
    if math.isinf(value):
        return b"inf" if value > 0 else b"-inf"
    if value == int(value) and abs(value) < 1e17:
        return b"%d" % int(value)
    return repr(value).encode()


def now_ms():
    return int(time.time() * 1000)


def normalize_range(start, end, length):
    if start < 0:
        start += length
    if end < 0:
        end += length
    start = max(start, 0)
    end = min(end, length - 1)
    if length == 0 or start >= length or start > end:
        return None
    return start, end
