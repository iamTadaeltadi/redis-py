from collections import deque
from itertools import islice


class List:
    type_name = "list"

    def __init__(self, values=()):
        self._items = deque(values)

    def __len__(self):
        return len(self._items)

    def __iter__(self):
        return iter(self._items)

    def clone(self):
        return List(self._items)

    def rpush(self, *values):
        self._items.extend(values)
        return len(self._items)

    def lpush(self, *values):
        self._items.extendleft(values)
        return len(self._items)

    def lrange(self, start, end):
        return list(islice(self._items, start, end + 1))

    def lpop(self, count=1):
        return [self._items.popleft() for _ in range(min(count, len(self._items)))]

    def rpop(self, count=1):
        return [self._items.pop() for _ in range(min(count, len(self._items)))]

    def _position(self, index):
        if index < 0:
            index += len(self._items)
        if 0 <= index < len(self._items):
            return index
        return None

    def index(self, index):
        position = self._position(index)
        return None if position is None else self._items[position]

    def set(self, index, value):
        position = self._position(index)
        if position is None:
            return False
        self._items[position] = value
        return True

    def remove(self, count, value):
        limit = abs(count) or len(self._items)
        source = reversed(self._items) if count < 0 else iter(self._items)
        kept = []
        removed = 0
        for item in source:
            if item == value and removed < limit:
                removed += 1
            else:
                kept.append(item)
        if count < 0:
            kept.reverse()
        self._items = deque(kept)
        return removed

    def trim(self, start, end):
        self._items = deque(islice(self._items, start, end + 1))

    def insert(self, pivot, value, before):
        for position, item in enumerate(self._items):
            if item == pivot:
                self._items.insert(position if before else position + 1, value)
                return len(self._items)
        return -1
