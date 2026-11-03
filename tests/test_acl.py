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
            [b"flags", [b"on", b"nopass"], b"passwords", []],
        )
        self.assertIsNone(await self.cmd("ACL", "GETUSER", "ghost"))

    async def test_setuser_and_auth(self):
        self.assertEqual(await self.cmd("ACL", "SETUSER", "alice", "on", ">secret"), "OK")
        flags, passwords = (await self.cmd("ACL", "GETUSER", "alice"))[1::2]
        self.assertEqual(flags, [b"on"])
        self.assertEqual(passwords, [hash_password("secret").encode()])
        self.assertError(await self.cmd("AUTH", "alice", "wrong"), "WRONGPASS")
        self.assertEqual(await self.cmd("AUTH", "alice", "secret"), "OK")
        self.assertEqual(await self.cmd("ACL", "WHOAMI"), b"alice")

    async def test_disabled_users_cannot_authenticate(self):
        await self.cmd("ACL", "SETUSER", "bob", ">pw")
        self.assertError(await self.cmd("AUTH", "bob", "pw"), "WRONGPASS")
        await self.cmd("ACL", "SETUSER", "bob", "on")
        self.assertEqual(await self.cmd("AUTH", "bob", "pw"), "OK")
        await self.cmd("ACL", "SETUSER", "bob", "off")
        self.assertError(await self.cmd("AUTH", "bob", "pw"), "WRONGPASS")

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
