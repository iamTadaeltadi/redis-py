from app.command import replay
from app.propagation import encode_commands
from tests.helpers import CommandTestCase, decode
from tests.test_server import ServerTestCase


class PermissionTestCase(CommandTestCase):
    async def login(self, *rules, name="alice"):
        await self.cmd("ACL", "SETUSER", name, "on", "nopass", *rules)
        client = self.new_client()
        self.assertEqual(await self.cmd("AUTH", name, "x", client=client), "OK")
        return client


class CommandPermissionTests(PermissionTestCase):
    async def test_new_users_can_run_nothing(self):
        alice = await self.login()
        self.assertError(
            await self.cmd("PING", client=alice), "NOPERM User alice has no permissions to run the 'ping' command"
        )
        self.assertError(await self.cmd("GET", "k", client=alice), "NOPERM User alice has no permissions")

    async def test_categories_and_single_commands(self):
        alice = await self.login("allkeys", "+@read", "+set", "-ttl")
        self.assertEqual(await self.cmd("SET", "k", "v", client=alice), "OK")
        self.assertEqual(await self.cmd("GET", "k", client=alice), b"v")
        self.assertError(await self.cmd("TTL", "k", client=alice), "NOPERM User alice")
        self.assertError(await self.cmd("DEL", "k", client=alice), "NOPERM User alice")
        self.assertError(await self.cmd("FLUSHALL", client=alice), "NOPERM User alice")

    async def test_subcommand_rules(self):
        alice = await self.login("+config|get", "+@connection")
        self.assertEqual(await self.cmd("CONFIG", "GET", "port", client=alice), [b"port", b"6379"])
        self.assertError(
            await self.cmd("CONFIG", "SET", "appendfsync", "no", client=alice),
            "NOPERM User alice has no permissions to run the 'config|set' command",
        )
        bob = await self.login("+@all", "-config|set", "allkeys", name="bob")
        self.assertEqual(await self.cmd("CONFIG", "GET", "port", client=bob), [b"port", b"6379"])
        self.assertError(await self.cmd("CONFIG", "SET", "appendfsync", "no", client=bob), "NOPERM User bob")

    async def test_authentication_commands_are_always_allowed(self):
        alice = await self.login()
        self.assertEqual(await self.cmd("AUTH", "default", "any", client=alice), "OK")
        self.assertEqual(await self.cmd("PING", client=alice), "PONG")

    async def test_rule_changes_apply_to_open_connections(self):
        alice = await self.login("allkeys", "+get")
        self.assertIsNone(await self.cmd("GET", "k", client=alice))
        await self.cmd("ACL", "SETUSER", "alice", "-get")
        self.assertError(await self.cmd("GET", "k", client=alice), "NOPERM")
        await self.cmd("ACL", "SETUSER", "alice", "+get")
        await self.cmd("ACL", "DELUSER", "alice")
        self.assertError(await self.cmd("GET", "k", client=alice), "NOPERM")

    async def test_denied_commands_abort_a_transaction(self):
        alice = await self.login("allkeys", "+@transaction", "+get")
        await self.cmd("MULTI", client=alice)
        self.assertEqual(await self.cmd("GET", "k", client=alice), "QUEUED")
        self.assertError(await self.cmd("SET", "k", "v", client=alice), "NOPERM")
        self.assertError(await self.cmd("EXEC", client=alice), "EXECABORT")
        self.assertIsNone(await self.cmd("GET", "k"))

    async def test_denied_writes_are_not_logged(self):
        class Log:
            writes = []

            def write(self, data):
                self.writes.append(data)

        self.deps.aof = Log()
        alice = await self.login("~mine", "+set")
        self.deps.aof.writes.clear()
        await self.cmd("SET", "other", "v", client=alice)
        await self.cmd("DEL", "mine", client=alice)
        self.assertEqual(self.deps.aof.writes, [])

    async def test_replayed_commands_skip_permission_checks(self):
        self.deps.acl.default_user.reset()
        data = encode_commands([[b"SET", b"k", b"v"]])
        self.assertEqual(await replay(data, self.deps), 1)
        self.assertEqual(self.deps.store.get(b"k").value, b"v")


class KeyPermissionTests(PermissionTestCase):
    async def test_key_patterns_limit_access(self):
        alice = await self.login("+@all", "~cache:*")
        self.assertEqual(await self.cmd("SET", "cache:1", "v", client=alice), "OK")
        self.assertError(
            await self.cmd("SET", "session:1", "v", client=alice),
            "NOPERM No permissions to access the 'session:1' key",
        )
        self.assertError(await self.cmd("GET", "session:1", client=alice), "NOPERM No permissions")
        self.assertEqual(await self.cmd("PING", client=alice), "PONG")

    async def test_every_key_of_a_command_is_checked(self):
        alice = await self.login("+@all", "~a*")
        self.assertEqual(await self.cmd("MSET", "a1", "1", "a2", "2", client=alice), "OK")
        self.assertError(await self.cmd("MSET", "a1", "1", "b1", "2", client=alice), "NOPERM No permissions to access the 'b1' key")
        self.assertError(await self.cmd("DEL", "a1", "zz", client=alice), "NOPERM")
        self.assertError(await self.cmd("BLPOP", "a1", "queue", "0", client=alice), "NOPERM")
        self.assertEqual(await self.cmd("GET", "a1", client=alice), b"1")

    async def test_read_only_and_write_only_patterns(self):
        alice = await self.login("+@all", "%R~ro:*", "%W~wo:*")
        await self.cmd("SET", "ro:k", "5")
        self.assertEqual(await self.cmd("GET", "ro:k", client=alice), b"5")
        self.assertError(await self.cmd("SET", "ro:k", "6", client=alice), "NOPERM")
        self.assertEqual(await self.cmd("SET", "wo:k", "1", client=alice), "OK")
        self.assertError(await self.cmd("GET", "wo:k", client=alice), "NOPERM")
        self.assertError(await self.cmd("INCR", "wo:k", client=alice), "NOPERM")
        self.assertError(await self.cmd("INCR", "ro:k", client=alice), "NOPERM")

    async def test_source_and_destination_need_different_access(self):
        alice = await self.login("+@all", "%R~src", "%W~dst")
        await self.cmd("SET", "src", "v")
        self.assertEqual(await self.cmd("COPY", "src", "dst", client=alice), 1)
        self.assertError(await self.cmd("COPY", "dst", "src", client=alice), "NOPERM")
        await self.cmd("SADD", "src2", "m")
        self.assertError(await self.cmd("SUNIONSTORE", "dst", "src2", client=alice), "NOPERM No permissions to access the 'src2' key")

    async def test_stream_keys_are_found_after_the_streams_keyword(self):
        alice = await self.login("+@all", "~jobs")
        await self.cmd("XADD", "jobs", "1-0", "a", "b")
        await self.cmd("XADD", "audit", "1-0", "a", "b")
        self.assertEqual(len(await self.cmd("XREAD", "STREAMS", "jobs", "0", client=alice)), 1)
        self.assertError(await self.cmd("XREAD", "STREAMS", "audit", "0", client=alice), "NOPERM")
        self.assertError(
            await self.cmd("XREAD", "STREAMS", "jobs", "audit", "0", "0", client=alice), "NOPERM"
        )
        self.assertError(await self.cmd("XGROUP", "CREATE", "audit", "g", "$", client=alice), "NOPERM")
        self.assertEqual(await self.cmd("XGROUP", "CREATE", "jobs", "g", "$", client=alice), "OK")


class DryRunTests(PermissionTestCase):
    async def test_dryrun_reports_what_would_happen(self):
        await self.login("+get", "~cache:*")
        self.assertEqual(await self.cmd("ACL", "DRYRUN", "alice", "GET", "cache:1"), "OK")
        self.assertEqual(
            await self.cmd("ACL", "DRYRUN", "alice", "SET", "cache:1", "v"),
            b"User alice has no permissions to run the 'set' command",
        )
        self.assertEqual(
            await self.cmd("ACL", "DRYRUN", "alice", "GET", "other"),
            b"No permissions to access the 'other' key",
        )
        self.assertIsNone(await self.cmd("GET", "cache:1"))

    async def test_dryrun_errors(self):
        self.assertError(await self.cmd("ACL", "DRYRUN", "ghost", "GET", "k"), "ERR User 'ghost' not found")
        self.assertError(await self.cmd("ACL", "DRYRUN", "default", "NOPE"), "ERR Command 'NOPE' not found")
        self.assertError(await self.cmd("ACL", "DRYRUN", "default", "GET"), "ERR wrong number of arguments")
        self.assertError(await self.cmd("ACL", "DRYRUN", "default"), "ERR wrong number of arguments")


class WirePermissionTests(ServerTestCase):
    async def test_restricted_user_over_a_real_connection(self):
        admin = await self.connect()
        await admin.call("ACL", "SETUSER", "reader", "on", ">pw", "+@read", "+ping", "~public:*")
        await admin.call("SET", "public:a", "1")
        await admin.call("SET", "private:a", "2")
        reader = await self.connect()
        self.assertEqual(await reader.call("AUTH", "reader", "pw"), "OK")
        self.assertEqual(await reader.call("GET", "public:a"), b"1")
        self.assertTrue((await reader.call("GET", "private:a")).message.startswith("NOPERM No permissions"))
        self.assertTrue((await reader.call("SET", "public:a", "x")).message.startswith("NOPERM User reader"))
        self.assertEqual(await reader.call("PING"), "PONG")
        self.assertEqual(await admin.call("GET", "public:a"), b"1")


class ChannelPermissionTests(PermissionTestCase):
    async def test_new_users_cannot_use_any_channel(self):
        alice = await self.login("+@pubsub")
        self.assertError(
            await self.cmd("PUBLISH", "news", "hi", client=alice),
            "NOPERM No permissions to access the 'news' channel",
        )
        self.assertError(await self.cmd("SUBSCRIBE", "news", client=alice), "NOPERM No permissions")
        self.assertEqual(self.deps.pubsub.subscription_count(alice), 0)

    async def test_channel_patterns_limit_publish_and_subscribe(self):
        alice = await self.login("+@pubsub", "&news.*")
        self.assertEqual(await self.cmd("PUBLISH", "news.uk", "hi", client=alice), 0)
        self.assertError(await self.cmd("PUBLISH", "sport", "hi", client=alice), "NOPERM")
        self.assertEqual(await self.cmd("SUBSCRIBE", "news.uk", client=alice), [b"subscribe", b"news.uk", 1])
        self.assertError(await self.cmd("SUBSCRIBE", "news.fr", "sport", client=alice), "NOPERM")
        self.assertEqual(alice.channels, {b"news.uk"})

    async def test_pattern_subscriptions_must_match_a_rule_exactly(self):
        alice = await self.login("+@pubsub", "&news.*")
        self.assertEqual(await self.cmd("PSUBSCRIBE", "news.*", client=alice), [b"psubscribe", b"news.*", 1])
        self.assertError(await self.cmd("PSUBSCRIBE", "news.u*", client=alice), "NOPERM")
        self.assertError(await self.cmd("PSUBSCRIBE", "*", client=alice), "NOPERM")

    async def test_allchannels_opens_everything(self):
        alice = await self.login("+@pubsub", "allchannels")
        self.assertEqual(await self.cmd("PUBLISH", "anything", "hi", client=alice), 0)
        self.assertEqual(await self.cmd("PSUBSCRIBE", "any*", client=alice), [b"psubscribe", b"any*", 1])
        self.assertEqual(await self.cmd("PUBLISH", "anything", "hi"), 1)

    async def test_unsubscribing_is_never_blocked_by_channel_rules(self):
        alice = await self.login("+@pubsub", "&a")
        await self.cmd("SUBSCRIBE", "a", client=alice)
        await self.cmd("ACL", "SETUSER", "alice", "resetchannels")
        self.assertEqual(await self.cmd("UNSUBSCRIBE", "a", client=alice), [b"unsubscribe", b"a", 0])

    async def test_dryrun_reports_channel_denials(self):
        await self.login("+@pubsub", "&ok")
        self.assertEqual(await self.cmd("ACL", "DRYRUN", "alice", "PUBLISH", "ok", "m"), "OK")
        self.assertEqual(
            await self.cmd("ACL", "DRYRUN", "alice", "PUBLISH", "no", "m"),
            b"No permissions to access the 'no' channel",
        )

    async def test_messages_reach_a_restricted_subscriber(self):
        alice = await self.login("+@pubsub", "&room")
        await self.cmd("SUBSCRIBE", "room", client=alice)
        alice.writer.take()
        self.assertEqual(await self.cmd("PUBLISH", "room", "hello"), 1)
        self.assertEqual(decode(alice.writer.take()), [b"message", b"room", b"hello"])
