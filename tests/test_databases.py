import unittest

from app.config import Config, ConfigError, parse
from app.server import build_deps


class DatabaseSetupTests(unittest.TestCase):
    def test_sixteen_databases_by_default(self):
        deps = build_deps()
        self.assertEqual(len(deps.stores), 16)
        self.assertEqual(len(deps.databases), 16)
        self.assertIs(deps.stores[0], deps.store)
        self.assertIs(deps.databases[0], deps.db)
        self.assertEqual(len({id(store) for store in deps.stores}), 16)

    def test_each_database_wraps_its_own_store(self):
        deps = build_deps()
        for store, database in zip(deps.stores, deps.databases):
            self.assertIs(database.store, store)

    def test_count_follows_config(self):
        self.assertEqual(len(build_deps(Config(databases=4)).stores), 4)
        self.assertEqual(parse(["--databases", "32"]).databases, 32)

    def test_rejects_bad_counts(self):
        for value in ("0", "-1", "many"):
            with self.assertRaises(ConfigError):
                parse(["--databases", value])
