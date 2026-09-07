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

    @property
    def is_master(self):
        return self.replica_of is None

    @property
    def is_replica(self):
        return self.replica_of is not None
