import asyncio

from app.util import now_ms


class Entry:
    __slots__ = ("value", "expires_at")

    def __init__(self, value, expires_at=None):
        self.value = value
        self.expires_at = expires_at


def type_name(value):
    if isinstance(value, bytes):
        return "string"
    if isinstance(value, dict):
        return "hash"
    if isinstance(value, set):
        return "set"
    return value.type_name


def copy_value(value):
    if isinstance(value, bytes):
        return value
    if isinstance(value, (dict, set)):
        return type(value)(value)
    return value.clone()


class Waiter:
    def __init__(self):
        self.event = asyncio.Event()


class Store:
    def __init__(self):
        self._data = {}
        self._versions = {}
        self._watched = {}
        self._clock = 0
        self._sweep = []
        self._waiting = {}

    def __len__(self):
        return len(self._data)

    def get(self, key):
        entry = self._data.get(key)
        if entry is not None and entry.expires_at is not None and entry.expires_at <= now_ms():
            self.delete(key)
            return None
        return entry

    def set(self, key, value, expires_at=None):
        self._data[key] = Entry(value, expires_at)
        self.touch(key)

    def update(self, key, value):
        entry = self.get(key)
        if entry is None:
            self.set(key, value)
            return
        entry.value = value
        self.touch(key)

    def delete(self, key):
        if self._data.pop(key, None) is None:
            return False
        self.touch(key)
        return True

    def keys(self):
        return [key for key in list(self._data) if self.get(key) is not None]

    def clear(self):
        for key in self._data:
            self.touch(key)
        self._data.clear()

    def swap(self, other):
        self._data, other._data = other._data, self._data
        self._sweep, other._sweep = [], []
        for store in (self, other):
            for key in list(store._watched):
                store.touch(key)
            for key in list(store._waiting):
                if key in store._data:
                    store.notify(key)

    def touch(self, key):
        if key in self._watched:
            self._clock += 1
            self._versions[key] = self._clock

    def version(self, key):
        return self._versions.get(key, 0)

    def watch(self, key):
        self._watched[key] = self._watched.get(key, 0) + 1
        return self.version(key)

    def unwatch(self, key):
        remaining = self._watched.get(key, 0) - 1
        if remaining > 0:
            self._watched[key] = remaining
            return
        self._watched.pop(key, None)
        self._versions.pop(key, None)

    def expire_cycle(self, limit=100):
        now = now_ms()
        removed = 0
        refilled = False
        for _ in range(limit):
            if not self._sweep:
                if refilled:
                    break
                self._sweep = list(self._data)
                refilled = True
                if not self._sweep:
                    break
            key = self._sweep.pop()
            entry = self._data.get(key)
            if entry is not None and entry.expires_at is not None and entry.expires_at <= now:
                self.delete(key)
                removed += 1
        return removed

    def notify(self, key, count=None):
        for waiter in self._waiting.get(key, ()):
            if count is not None and count <= 0:
                break
            if waiter.event.is_set():
                continue
            waiter.event.set()
            if count is not None:
                count -= 1

    def register_waiter(self, keys):
        waiter = Waiter()
        for key in keys:
            self._waiting.setdefault(key, []).append(waiter)
        return waiter

    def remove_waiter(self, keys, waiter):
        for key in keys:
            waiters = self._waiting.get(key)
            if not waiters:
                continue
            if waiter in waiters:
                waiters.remove(waiter)
            if not waiters:
                del self._waiting[key]

    async def wait(self, keys, timeout=None):
        waiter = self.register_waiter(keys)
        try:
            await asyncio.wait_for(waiter.event.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False
        finally:
            self.remove_waiter(keys, waiter)
