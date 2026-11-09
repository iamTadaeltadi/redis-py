import os

from app.aof.manifest import find_active_incremental, load_manifest


def directory(config):
    return os.path.join(config.dir, config.aof.append_dir_name)


def manifest_path(config):
    return os.path.join(directory(config), config.aof.append_file_name + ".manifest")


def initialize(config):
    os.makedirs(directory(config), exist_ok=True)
    path = manifest_path(config)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return
    filename = "%s.1.incr.aof" % config.aof.append_file_name
    with open(os.path.join(directory(config), filename), "ab"):
        pass
    with open(path, "w") as handle:
        handle.write("file %s seq 1 type i\n" % filename)


def active_path(config):
    active = find_active_incremental(load_manifest(manifest_path(config)))
    return os.path.join(directory(config), active.filename)


class Aof:
    def __init__(self, config, handle):
        self.config = config
        self._handle = handle
        self._dirty = False

    def write(self, data):
        self._handle.write(data)
        self._handle.flush()
        if self.config.aof.append_fsync == "always":
            os.fsync(self._handle.fileno())
        else:
            self._dirty = True

    def sync(self):
        if self._dirty:
            os.fsync(self._handle.fileno())
            self._dirty = False

    def close(self):
        self.sync()
        self._handle.close()


def open_aof(config):
    if not config.aof.append_only:
        return None
    return Aof(config, open(active_path(config), "ab"))


def read_all(config):
    with open(active_path(config), "rb") as handle:
        return handle.read()
