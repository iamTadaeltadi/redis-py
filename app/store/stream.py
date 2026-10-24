import bisect

from app.errors import RedisError
from app.util import now_ms

INVALID_ID = "ERR Invalid stream ID specified as stream command argument"
ZERO_ID = "ERR The ID specified in XADD must be greater than 0-0"
SMALLER_ID = "ERR The ID specified in XADD is equal or smaller than the target stream top item"

MAX_PART = 2**64 - 1


def _part(raw):
    if not raw.isdigit() or int(raw) > MAX_PART:
        raise RedisError(INVALID_ID)
    return int(raw)


def parse_id(raw, missing_sequence=0):
    head, separator, tail = raw.partition(b"-")
    if separator:
        return _part(head), _part(tail)
    return _part(head), missing_sequence


def format_id(entry_id):
    return b"%d-%d" % entry_id


def _entry_id(entry):
    return entry[0]


class Stream:
    type_name = "stream"

    def __init__(self):
        self.entries = []
        self.last_id = (0, 0)

    def __len__(self):
        return len(self.entries)

    def clone(self):
        copy = Stream()
        copy.entries = [(entry_id, list(fields)) for entry_id, fields in self.entries]
        copy.last_id = self.last_id
        return copy

    def next_id(self, spec):
        last_ms, last_sequence = self.last_id
        if spec == b"*":
            milliseconds = now_ms()
            if milliseconds <= last_ms:
                return last_ms, last_sequence + 1
            return milliseconds, 0
        head, separator, tail = spec.partition(b"-")
        milliseconds = _part(head)
        if separator and tail == b"*":
            sequence = last_sequence + 1 if milliseconds == last_ms else 0
        else:
            sequence = _part(tail) if separator else 0
        entry_id = (milliseconds, sequence)
        if entry_id == (0, 0):
            raise RedisError(ZERO_ID)
        if entry_id <= self.last_id:
            raise RedisError(SMALLER_ID)
        return entry_id

    def add(self, spec, fields):
        entry_id = self.next_id(spec)
        self.entries.append((entry_id, fields))
        self.last_id = entry_id
        return entry_id

    def range(self, start, end, count=None, reverse=False):
        low = bisect.bisect_left(self.entries, start, key=_entry_id)
        high = bisect.bisect_right(self.entries, end, key=_entry_id)
        selected = self.entries[low:high]
        if reverse:
            selected.reverse()
        return selected if count is None else selected[:count]

    def after(self, entry_id, count=None):
        low = bisect.bisect_right(self.entries, entry_id, key=_entry_id)
        selected = self.entries[low:]
        return selected if count is None else selected[:count]

    def delete(self, ids):
        wanted = set(ids)
        kept = [entry for entry in self.entries if entry[0] not in wanted]
        removed = len(self.entries) - len(kept)
        self.entries = kept
        return removed

    def trim(self, max_length):
        excess = len(self.entries) - max_length
        if excess <= 0:
            return 0
        del self.entries[:excess]
        return excess
