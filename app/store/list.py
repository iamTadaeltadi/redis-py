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
