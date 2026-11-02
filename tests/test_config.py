import os
import unittest

from app.config import Config, ConfigError, parse


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        config = Config()
        self.assertEqual(config.port, 6379)
        self.assertEqual(config.dir, os.getcwd())
        self.assertTrue(config.is_master)
        self.assertFalse(config.aof.append_only)
        self.assertEqual(config.aof.append_fsync, "everysec")
        self.assertEqual(len(config.replica_id), 40)

    def test_replica_ids_are_unique(self):
        self.assertNotEqual(Config().replica_id, Config().replica_id)

    def test_parses_basic_options(self):
        config = parse(["--port", "7000", "--dir", "/tmp/data", "--dbfilename", "x.rdb"])
        self.assertEqual(config.port, 7000)
        self.assertEqual(config.dir, os.path.abspath("/tmp/data"))
        self.assertEqual(config.db_filename, "x.rdb")

    def test_parses_replicaof(self):
        config = parse(["--replicaof", "localhost 6380"])
        self.assertTrue(config.is_replica)
        self.assertEqual(config.replica_of.host, "localhost")
        self.assertEqual(config.replica_of.port, 6380)

    def test_parses_aof_options(self):
        config = parse(
            ["--appendonly", "yes", "--appendfsync", "ALWAYS", "--appenddirname", "aof"]
        )
        self.assertTrue(config.aof.append_only)
        self.assertEqual(config.aof.append_fsync, "always")
        self.assertEqual(config.aof.append_dir_name, "aof")

    def test_rejects_invalid_values(self):
        for argv in (
            ["--port", "0"],
            ["--port", "abc"],
            ["--replicaof", "localhost"],
            ["--appendonly", "maybe"],
            ["--appendfsync", "sometimes"],
            ["--port"],
            ["--unknown", "1"],
            ["stray"],
        ):
            with self.assertRaises(ConfigError):
                parse(argv)

    def test_parses_requirepass(self):
        self.assertEqual(parse(["--requirepass", "secret"]).require_pass, "secret")
