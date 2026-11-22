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


class Pending:
    __slots__ = ("consumer", "delivered_at", "deliveries")

    def __init__(self, consumer, delivered_at, deliveries=0):
        self.consumer = consumer
        self.delivered_at = delivered_at
        self.deliveries = deliveries


class Consumer:
    def __init__(self, name, seen_at):
        self.name = name
        self.seen_at = seen_at
        self.active_at = -1
        self.pending = set()


class Group:
    def __init__(self, last_id, entries_read=0):
        self.last_id = last_id
        self.entries_read = entries_read
        self.pending = {}
        self.consumers = {}

    def ensure_consumer(self, name, now):
        consumer = self.consumers.get(name)
        if consumer is not None:
            return consumer, False
        consumer = Consumer(name, now)
        self.consumers[name] = consumer
        return consumer, True

    def deliver(self, entry_id, consumer, now, deliveries=None):
        pending = self.pending.get(entry_id)
        if pending is None:
            pending = Pending(consumer, now)
            self.pending[entry_id] = pending
        elif pending.consumer is not consumer:
            pending.consumer.pending.discard(entry_id)
            pending.consumer = consumer
        consumer.pending.add(entry_id)
        pending.delivered_at = now
        pending.deliveries = pending.deliveries + 1 if deliveries is None else deliveries
        return pending

    def ack(self, entry_id):
        pending = self.pending.pop(entry_id, None)
        if pending is None:
            return False
        pending.consumer.pending.discard(entry_id)
        return True

    def delete_consumer(self, name):
        consumer = self.consumers.pop(name, None)
        if consumer is None:
            return 0
        for entry_id in consumer.pending:
            del self.pending[entry_id]
        return len(consumer.pending)

    def pending_ids(self, start=(0, 0), end=(MAX_PART, MAX_PART), consumer=None):
        source = self.pending if consumer is None else consumer.pending
        return sorted(entry_id for entry_id in source if start <= entry_id <= end)

    def clone(self):
        copy = Group(self.last_id, self.entries_read)
        for name, consumer in self.consumers.items():
            twin = Consumer(name, consumer.seen_at)
            twin.active_at = consumer.active_at
            copy.consumers[name] = twin
        for entry_id, pending in self.pending.items():
            owner = copy.consumers[pending.consumer.name]
            owner.pending.add(entry_id)
            copy.pending[entry_id] = Pending(owner, pending.delivered_at, pending.deliveries)
        return copy


class Stream:
    type_name = "stream"

    def __init__(self):
        self.entries = []
        self.last_id = (0, 0)
        self.entries_added = 0
        self.max_deleted_id = (0, 0)
        self.groups = {}

    def __len__(self):
        return len(self.entries)

    @property
    def first_id(self):
        return self.entries[0][0] if self.entries else (0, 0)

    def clone(self):
        copy = Stream()
        copy.entries = [(entry_id, list(fields)) for entry_id, fields in self.entries]
        copy.last_id = self.last_id
        copy.entries_added = self.entries_added
        copy.max_deleted_id = self.max_deleted_id
        copy.groups = {name: group.clone() for name, group in self.groups.items()}
        return copy

    def get(self, entry_id):
        index = bisect.bisect_left(self.entries, entry_id, key=_entry_id)
        if index < len(self.entries) and self.entries[index][0] == entry_id:
            return self.entries[index][1]
        return None

    def count_after(self, entry_id):
        return len(self.entries) - bisect.bisect_right(self.entries, entry_id, key=_entry_id)

    def create_group(self, name, last_id, entries_read=None):
        if entries_read is None:
            entries_read = self.entries_added - self.count_after(last_id)
        group = Group(last_id, entries_read)
        self.groups[name] = group
        return group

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
        self.entries_added += 1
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
        removed = [entry[0] for entry in self.entries if entry[0] in wanted]
        if not removed:
            return 0
        self.entries = [entry for entry in self.entries if entry[0] not in wanted]
        self.max_deleted_id = max(self.max_deleted_id, removed[-1])
        return len(removed)

    def trim(self, max_length):
        excess = len(self.entries) - max_length
        if excess <= 0:
            return 0
        del self.entries[:excess]
        return excess
