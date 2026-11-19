import os
import secrets
from dataclasses import dataclass, field


@dataclass
class AofConfig:
    append_only: bool = False
    append_dir_name: str = "appendonlydir"
    append_file_name: str = "appendonly.aof"
    append_fsync: str = "everysec"


@dataclass
class MasterAddress:
    host: str
    port: int


def generate_replica_id():
    return secrets.token_hex(20)


@dataclass
class Config:
    port: int = 6379
    bind: str = "0.0.0.0"
    dir: str = field(default_factory=os.getcwd)
    db_filename: str = "dump.rdb"
    replica_of: MasterAddress = None
    replica_id: str = field(default_factory=generate_replica_id)
    aof: AofConfig = field(default_factory=AofConfig)
    require_pass: str = None
    databases: int = 16

    @property
    def is_master(self):
        return self.replica_of is None

    @property
    def is_replica(self):
        return self.replica_of is not None


class ConfigError(ValueError):
    pass


def _parse_port(raw, label):
    if not raw.isdigit() or not 0 < int(raw) < 65536:
        raise ConfigError("invalid %s: %s" % (label, raw))
    return int(raw)


def _parse_databases(raw):
    if not raw.isdigit() or int(raw) < 1:
        raise ConfigError("invalid --databases value: %s" % raw)
    return int(raw)


def _parse_replica_of(raw):
    parts = raw.split()
    if len(parts) != 2:
        raise ConfigError('--replicaof format "host port"')
    return MasterAddress(parts[0], _parse_port(parts[1], "master port"))


def _parse_yes_no(raw):
    value = raw.lower()
    if value not in ("yes", "no"):
        raise ConfigError("invalid --appendonly value: %s" % raw)
    return value == "yes"


def _parse_fsync(raw):
    value = raw.lower()
    if value not in ("always", "everysec", "no"):
        raise ConfigError("invalid --appendfsync value: %s" % value)
    return value


def parse(argv):
    config = Config()
    index = 0
    while index < len(argv):
        option = argv[index]
        if not option.startswith("--"):
            raise ConfigError("unknown argument: %s" % option)
        if index + 1 >= len(argv):
            raise ConfigError("%s requires a value" % option)
        value = argv[index + 1]
        index += 2
        if option == "--port":
            config.port = _parse_port(value, "port")
        elif option == "--bind":
            config.bind = value
        elif option == "--dir":
            config.dir = os.path.abspath(value)
        elif option == "--dbfilename":
            config.db_filename = value
        elif option == "--replicaof":
            config.replica_of = _parse_replica_of(value)
        elif option == "--appendonly":
            config.aof.append_only = _parse_yes_no(value)
        elif option == "--appenddirname":
            config.aof.append_dir_name = value
        elif option == "--appendfilename":
            config.aof.append_file_name = value
        elif option == "--appendfsync":
            config.aof.append_fsync = _parse_fsync(value)
        elif option == "--requirepass":
            config.require_pass = value
        elif option == "--databases":
            config.databases = _parse_databases(value)
        else:
            raise ConfigError("unknown argument: %s" % option)
    return config
