from app.util import now_ms


class Entry:
    __slots__ = ("value", "expires_at")

    def __init__(self, value, expires_at=None):
        self.value = value
        self.expires_at = expires_at


def type_name(value):
    if isinstance(value, bytes):
        return "string"
    return value.type_name


class Store:
    def __init__(self):
        self._data = {}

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

    def update(self, key, value):
        entry = self.get(key)
        if entry is None:
            self.set(key, value)
            return
        entry.value = value

    def delete(self, key):
        if self._data.pop(key, None) is None:
            return False
        return True

    def keys(self):
        return [key for key in list(self._data) if self.get(key) is not None]

    def clear(self):
        self._data.clear()
