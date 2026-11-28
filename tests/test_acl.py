import unittest

from app.acl.manager import AclManager
from app.acl.user import User, hash_password
from app.config import Config
from tests.helpers import CommandTestCase


class UserTests(unittest.TestCase):
    def test_new_users_are_disabled(self):
        user = User("alice")
        self.assertFalse(user.enabled)
        self.assertEqual(user.flags, ["off"])

    def test_passwords_are_stored_hashed(self):
        user = User("alice")
        user.set_password("secret")
        self.assertEqual(user.passwords, [hash_password("secret")])
        self.assertEqual(len(user.passwords[0]), 64)
        self.assertTrue(user.validate_password(b"secret"))
        self.assertFalse(user.validate_password("wrong"))

    def test_setting_a_password_clears_nopass(self):
        user = User("alice")
        user.allow_any_password()
        self.assertTrue(user.validate_password("anything"))
        user.set_password("secret")
        self.assertFalse(user.has_flag("nopass"))
        self.assertFalse(user.validate_password("anything"))

    def test_remove_password(self):
        user = User("alice")
        user.set_password("one")
        user.set_password("two")
        user.remove_password("one")
        self.assertFalse(user.validate_password("one"))
        self.assertTrue(user.validate_password("two"))

    def test_command_rules_apply_in_order(self):
        user = User("alice")
        self.assertFalse(user.can_run("get", None, {"read", "string"}))
        user.add_command_rule(True, "@read")
        user.add_command_rule(False, "keys")
        user.add_command_rule(True, "config|get")
        self.assertTrue(user.can_run("get", None, {"read", "string"}))
        self.assertFalse(user.can_run("set", None, {"write", "string"}))
        self.assertFalse(user.can_run("keys", None, {"read", "keyspace"}))
        self.assertTrue(user.can_run("config", "get", {"admin"}))
        self.assertFalse(user.can_run("config", "set", {"admin"}))
        self.assertFalse(user.can_run("config", None, {"admin"}))
        user.add_command_rule(True, "@all")
        self.assertEqual(user.commands, [("+", "@all")])
        user.add_command_rule(False, "config|set")
        self.assertTrue(user.can_run("config", "get", {"admin"}))
        self.assertFalse(user.can_run("config", "set", {"admin"}))

    def test_key_patterns_grant_read_and_write_separately(self):
        user = User("alice")
        self.assertFalse(user.can_access_key(b"cache:1", "r"))
        user.add_key_pattern("rw", b"cache:*")
        user.add_key_pattern("r", b"config:*")
        user.add_key_pattern("w", b"log")
        self.assertTrue(user.can_access_key(b"cache:1", "rw"))
        self.assertTrue(user.can_access_key(b"config:x", "r"))
        self.assertFalse(user.can_access_key(b"config:x", "w"))
        self.assertFalse(user.can_access_key(b"config:x", "rw"))
        self.assertTrue(user.can_access_key(b"log", "w"))
        self.assertFalse(user.can_access_key(b"log", "r"))
        self.assertFalse(user.can_access_key(b"other", "r"))

    def test_channel_patterns(self):
        user = User("alice")
        self.assertFalse(user.can_access_channel(b"news.uk"))
        user.add_channel_pattern(b"news.*")
        self.assertTrue(user.can_access_channel(b"news.uk"))
        self.assertFalse(user.can_access_channel(b"sport"))
        self.assertTrue(user.can_access_channel(b"news.*", literal=True))
        self.assertFalse(user.can_access_channel(b"news.u*", literal=True))
        user.add_channel_pattern(b"*")
        self.assertTrue(user.can_access_channel(b"anything*", literal=True))

    def test_deleted_users_lose_their_permissions(self):
        manager = AclManager()
        user = manager.get_or_create_user("alice")
        user.allow_everything()
        self.assertTrue(manager.delete_user("alice"))
        self.assertFalse(user.can_run("get", None, {"read"}))
        self.assertFalse(manager.delete_user("default"))
        self.assertTrue(manager.default_user.can_run("get", None, {"read"}))

    def test_manager_has_an_open_default_user(self):
        manager = AclManager()
        self.assertIs(manager.initial_user(), manager.default_user)
        self.assertIs(manager.authenticate("default", b"anything"), manager.default_user)
        self.assertIsNone(manager.authenticate("ghost", b"x"))


class AclCommandTests(CommandTestCase):
    async def test_whoami(self):
        self.assertEqual(await self.cmd("ACL", "WHOAMI"), b"default")

    async def test_getuser_default(self):
        self.assertEqual(
            await self.cmd("ACL", "GETUSER", "default"),
            [
                b"flags", [b"on", b"nopass"], b"passwords", [],
                b"commands", b"+@all", b"keys", b"~*", b"channels", b"&*", b"selectors", [],
            ],
        )
        self.assertIsNone(await self.cmd("ACL", "GETUSER", "ghost"))

    async def test_setuser_and_auth(self):
        self.assertEqual(await self.cmd("ACL", "SETUSER", "alice", "on", ">secret", "+acl"), "OK")
        flags, passwords = (await self.cmd("ACL", "GETUSER", "alice"))[1:4:2]
        self.assertEqual(flags, [b"on"])
        self.assertEqual(passwords, [hash_password("secret").encode()])
        self.assertError(await self.cmd("AUTH", "alice", "wrong"), "WRONGPASS")
        self.assertEqual(await self.cmd("AUTH", "alice", "secret"), "OK")
        self.assertEqual(await self.cmd("ACL", "WHOAMI"), b"alice")

    async def test_disabled_users_cannot_authenticate(self):
        visitor = self.new_client()
        await self.cmd("ACL", "SETUSER", "bob", ">pw")
        self.assertError(await self.cmd("AUTH", "bob", "pw", client=visitor), "WRONGPASS")
        await self.cmd("ACL", "SETUSER", "bob", "on")
        self.assertEqual(await self.cmd("AUTH", "bob", "pw", client=visitor), "OK")
        await self.cmd("ACL", "SETUSER", "bob", "off")
        self.assertError(await self.cmd("AUTH", "bob", "pw", client=visitor), "WRONGPASS")

    async def test_setuser_rules(self):
        await self.cmd("ACL", "SETUSER", "carol", "on", ">a", ">b", "<a", "~*", "+@all")
        self.assertEqual(len((await self.cmd("ACL", "GETUSER", "carol"))[3]), 1)
        await self.cmd("ACL", "SETUSER", "carol", "nopass")
        self.assertEqual((await self.cmd("ACL", "GETUSER", "carol"))[1], [b"on", b"nopass"])
        self.assertError(await self.cmd("ACL", "SETUSER", "carol", "bogus"), "ERR Error in ACL SETUSER")

    async def test_default_user_password_requires_auth_on_new_connections(self):
        await self.cmd("ACL", "SETUSER", "default", ">hunter2")
        fresh = self.new_client()
        self.assertIsNone(fresh.user)
        self.assertError(await self.cmd("GET", "k", client=fresh), "NOAUTH")
        self.assertError(await self.cmd("AUTH", "nope", client=fresh), "WRONGPASS")
        self.assertEqual(await self.cmd("AUTH", "hunter2", client=fresh), "OK")
        self.assertIsNone(await self.cmd("GET", "k", client=fresh))

    async def test_list_users_and_deluser(self):
        await self.cmd("ACL", "SETUSER", "alice", "on", ">pw")
        self.assertEqual(await self.cmd("ACL", "USERS"), [b"alice", b"default"])
        listing = await self.cmd("ACL", "LIST")
        self.assertEqual(listing[1], b"user default on nopass ~* &* +@all")
        self.assertTrue(listing[0].startswith(b"user alice on #"))
        self.assertEqual(await self.cmd("ACL", "DELUSER", "alice", "default", "ghost"), 1)
        self.assertEqual(await self.cmd("ACL", "USERS"), [b"default"])

    async def test_new_users_start_without_permissions(self):
        await self.cmd("ACL", "SETUSER", "alice")
        info = await self.cmd("ACL", "GETUSER", "alice")
        self.assertEqual(info[4:], [b"commands", b"-@all", b"keys", b"", b"channels", b"resetchannels", b"selectors", []])
        self.assertEqual((await self.cmd("ACL", "LIST"))[0], b"user alice off resetchannels -@all")

    async def test_setuser_stores_command_key_and_channel_rules(self):
        await self.cmd(
            "ACL", "SETUSER", "alice", "on", "nopass", "~cache:*", "%R~config:*", "%W~log",
            "&news.*", "+@read", "+SET", "-keys", "+config|get",
        )
        info = dict(zip(*[iter(await self.cmd("ACL", "GETUSER", "alice"))] * 2))
        self.assertEqual(info[b"commands"], b"-@all +@read +set -keys +config|get")
        self.assertEqual(info[b"keys"], b"~cache:* %R~config:* %W~log")
        self.assertEqual(info[b"channels"], b"&news.*")
        self.assertEqual(
            (await self.cmd("ACL", "LIST"))[0],
            b"user alice on nopass ~cache:* %R~config:* %W~log &news.* -@all +@read +set -keys +config|get",
        )

    async def test_broad_rules_replace_earlier_ones(self):
        await self.cmd("ACL", "SETUSER", "alice", "+get", "+set", "allcommands", "-get")
        await self.cmd("ACL", "SETUSER", "alice", "~a", "resetkeys", "allkeys", "&x", "allchannels")
        info = await self.cmd("ACL", "GETUSER", "alice")
        self.assertEqual(info[5::2], [b"+@all -get", b"~*", b"&*", []])
        await self.cmd("ACL", "SETUSER", "alice", "+get", "nocommands", "resetchannels")
        self.assertEqual((await self.cmd("ACL", "GETUSER", "alice"))[5::2], [b"-@all", b"~*", b"resetchannels", []])
        await self.cmd("ACL", "SETUSER", "alice", "on", ">pw", "reset")
        self.assertEqual((await self.cmd("ACL", "LIST"))[0], b"user alice off resetchannels -@all")

    async def test_bad_rules_change_nothing(self):
        await self.cmd("ACL", "SETUSER", "alice", "on", "+get")
        before = await self.cmd("ACL", "GETUSER", "alice")
        for rule, message in (
            ("+nosuchcommand", "Unknown command or category name in ACL"),
            ("-@nosuchcategory", "Unknown command or category name in ACL"),
            ("%X~key", "Syntax error"),
            ("~", "Syntax error"),
            ("(~key +get)", "selectors are not supported"),
        ):
            reply = await self.cmd("ACL", "SETUSER", "alice", "+set", "~added", rule)
            self.assertError(reply, "ERR Error in ACL SETUSER modifier '%s': %s" % (rule, message))
        self.assertEqual(await self.cmd("ACL", "GETUSER", "alice"), before)
        self.assertError(await self.cmd("ACL", "SETUSER", "fresh", "+nope"), "ERR Error in ACL SETUSER")
        self.assertEqual(await self.cmd("ACL", "USERS"), [b"alice", b"default"])

    async def test_cat(self):
        categories = await self.cmd("ACL", "CAT")
        for name in (b"read", b"write", b"string", b"stream", b"admin", b"dangerous", b"pubsub"):
            self.assertIn(name, categories)
        strings = await self.cmd("ACL", "CAT", "string")
        self.assertIn(b"get", strings)
        self.assertNotIn(b"lpush", strings)
        self.assertEqual(await self.cmd("ACL", "CAT", "geo"), [b"geoadd", b"geodist", b"geopos", b"geosearch"])
        self.assertError(await self.cmd("ACL", "CAT", "nope"), "ERR Unknown category 'nope'")

    async def test_unknown_subcommand(self):
        self.assertError(await self.cmd("ACL", "BOGUS"), "ERR unknown subcommand")


class RequirePassTests(CommandTestCase):
    def make_config(self):
        return Config(require_pass="s3cret")

    async def test_commands_need_authentication(self):
        self.assertIsNone(self.client.user)
        self.assertError(await self.cmd("PING"), "NOAUTH")
        self.assertError(await self.cmd("AUTH", "bad"), "WRONGPASS")
        self.assertEqual(await self.cmd("AUTH", "default", "s3cret"), "OK")
        self.assertEqual(await self.cmd("PING"), "PONG")
