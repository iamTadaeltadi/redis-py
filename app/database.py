from app import errors
from app.errors import RedisError


class Database:
    def __init__(self, store):
        self.store = store

    def read(self, key, kind):
        entry = self.store.get(key)
        if entry is None:
            return None
        if not isinstance(entry.value, kind):
            raise RedisError(errors.WRONG_TYPE)
        return entry.value

    def edit(self, key, kind, create=False):
        value = self.read(key, kind)
        if value is None:
            if not create:
                return None
            value = kind()
            self.store.set(key, value)
            return value
        self.store.touch(key)
        return value

    def prune(self, key):
        entry = self.store.get(key)
        if entry is not None and len(entry.value) == 0:
            self.store.delete(key)
