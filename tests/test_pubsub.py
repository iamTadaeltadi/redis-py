from app.client import ClientMode
from app.errors import QuitSignal
from tests.helpers import CommandTestCase, decode_all


class PubSubTests(CommandTestCase):
    async def all_replies(self, *args, client=None):
        return decode_all(await self.raw(*args, client=client))

    async def test_subscribe_replies_once_per_channel(self):
        replies = await self.all_replies("SUBSCRIBE", "a", "b")
        self.assertEqual(replies, [[b"subscribe", b"a", 1], [b"subscribe", b"b", 2]])
        self.assertIs(self.client.mode, ClientMode.SUBSCRIBE)

    async def test_publish_delivers_to_subscribers(self):
        subscriber = self.new_client()
        await self.raw("SUBSCRIBE", "news", client=subscriber)
        self.assertEqual(await self.cmd("PUBLISH", "news", "hello"), 1)
        self.assertEqual(decode_all(subscriber.writer.take()), [[b"message", b"news", b"hello"]])
        self.assertEqual(await self.cmd("PUBLISH", "nobody", "hello"), 0)

    async def test_unsubscribe_leaves_subscribe_mode_when_empty(self):
        await self.raw("SUBSCRIBE", "a", "b")
        self.assertEqual(await self.all_replies("UNSUBSCRIBE", "a"), [[b"unsubscribe", b"a", 1]])
        self.assertIs(self.client.mode, ClientMode.SUBSCRIBE)
        self.assertEqual(await self.all_replies("UNSUBSCRIBE"), [[b"unsubscribe", b"b", 0]])
        self.assertIs(self.client.mode, ClientMode.NORMAL)
        self.assertEqual(await self.all_replies("UNSUBSCRIBE"), [[b"unsubscribe", None, 0]])

    async def test_subscribe_mode_restricts_commands(self):
        await self.raw("SUBSCRIBE", "a")
        self.assertError(await self.cmd("GET", "k"), "ERR Can't execute 'get'")
        self.assertEqual(await self.cmd("PING"), [b"pong", b""])
        self.assertEqual(await self.cmd("PING", "hi"), [b"pong", b"hi"])
        with self.assertRaises(QuitSignal):
            await self.raw("QUIT")

    async def test_subscribe_is_rejected_inside_multi(self):
        await self.cmd("MULTI")
        self.assertError(await self.cmd("SUBSCRIBE", "a"), "ERR SUBSCRIBE is not allowed inside MULTI")

    async def test_pattern_subscriptions(self):
        subscriber = self.new_client()
        replies = decode_all(await self.raw("PSUBSCRIBE", "news.*", client=subscriber))
        self.assertEqual(replies, [[b"psubscribe", b"news.*", 1]])
        self.assertEqual(await self.cmd("PUBLISH", "news.tech", "hi"), 1)
        self.assertEqual(await self.cmd("PUBLISH", "sports", "hi"), 0)
        self.assertEqual(
            decode_all(subscriber.writer.take()), [[b"pmessage", b"news.*", b"news.tech", b"hi"]]
        )
        replies = decode_all(await self.raw("PUNSUBSCRIBE", client=subscriber))
        self.assertEqual(replies, [[b"punsubscribe", b"news.*", 0]])
        self.assertIs(subscriber.mode, ClientMode.NORMAL)

    async def test_introspection(self):
        first, second = self.new_client(), self.new_client()
        await self.raw("SUBSCRIBE", "news", "chat", client=first)
        await self.raw("SUBSCRIBE", "news", client=second)
        await self.raw("PSUBSCRIBE", "n*", client=second)
        self.assertEqual(await self.cmd("PUBSUB", "CHANNELS"), [b"chat", b"news"])
        self.assertEqual(await self.cmd("PUBSUB", "CHANNELS", "n*"), [b"news"])
        self.assertEqual(await self.cmd("PUBSUB", "NUMSUB", "news", "none"), [b"news", 2, b"none", 0])
        self.assertEqual(await self.cmd("PUBSUB", "NUMPAT"), 1)
        self.assertError(await self.cmd("PUBSUB", "BOGUS"), "ERR unknown subcommand")

    async def test_disconnect_removes_subscriptions(self):
        subscriber = self.new_client()
        await self.raw("SUBSCRIBE", "news", client=subscriber)
        self.deps.pubsub.remove_client(subscriber)
        self.assertEqual(await self.cmd("PUBLISH", "news", "hello"), 0)
        self.assertEqual(await self.cmd("PUBSUB", "CHANNELS"), [])
