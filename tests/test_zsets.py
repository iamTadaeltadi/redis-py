from tests.helpers import CommandTestCase


class SortedSetTests(CommandTestCase):
    async def seed(self):
        await self.cmd("ZADD", "z", "1", "one", "2", "two", "3", "three")

    async def test_zadd_counts_new_members(self):
        self.assertEqual(await self.cmd("ZADD", "z", "1", "one", "2", "two"), 2)
        self.assertEqual(await self.cmd("ZADD", "z", "5", "one", "3", "three"), 1)
        self.assertEqual(await self.cmd("ZSCORE", "z", "one"), b"5")
        self.assertEqual(await self.cmd("TYPE", "z"), "zset")

    async def test_zadd_validates_arguments(self):
        self.assertError(await self.cmd("ZADD", "z", "abc", "one"), "ERR value is not a valid float")
        self.assertError(await self.cmd("ZADD", "z", "1", "one", "2"), "ERR syntax error")
        self.assertError(await self.cmd("ZADD", "z", "NX", "XX", "1", "one"), "ERR XX and NX")

    async def test_zadd_nx_and_xx(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZADD", "z", "NX", "9", "one", "4", "four"), 1)
        self.assertEqual(await self.cmd("ZSCORE", "z", "one"), b"1")
        self.assertEqual(await self.cmd("ZADD", "z", "XX", "9", "one", "5", "five"), 0)
        self.assertEqual(await self.cmd("ZSCORE", "z", "one"), b"9")
        self.assertIsNone(await self.cmd("ZSCORE", "z", "five"))

    async def test_zadd_gt_lt_and_ch(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZADD", "z", "GT", "CH", "0", "two", "9", "three"), 1)
        self.assertEqual(await self.cmd("ZSCORE", "z", "two"), b"2")
        self.assertEqual(await self.cmd("ZADD", "z", "LT", "CH", "0", "two"), 1)
        self.assertEqual(await self.cmd("ZSCORE", "z", "two"), b"0")

    async def test_zadd_incr(self):
        self.assertEqual(await self.cmd("ZADD", "z", "INCR", "2.5", "a"), b"2.5")
        self.assertEqual(await self.cmd("ZADD", "z", "INCR", "2.5", "a"), b"5")
        self.assertIsNone(await self.cmd("ZADD", "z", "NX", "INCR", "1", "a"))

    async def test_rank(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZRANK", "z", "one"), 0)
        self.assertEqual(await self.cmd("ZRANK", "z", "three"), 2)
        self.assertEqual(await self.cmd("ZREVRANK", "z", "three"), 0)
        self.assertEqual(await self.cmd("ZRANK", "z", "two", "WITHSCORE"), [1, b"2"])
        self.assertIsNone(await self.cmd("ZRANK", "z", "missing"))
        self.assertIsNone(await self.cmd("ZRANK", "missing", "one"))

    async def test_zrange_by_index(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZRANGE", "z", "0", "-1"), [b"one", b"two", b"three"])
        self.assertEqual(await self.cmd("ZRANGE", "z", "1", "1"), [b"two"])
        self.assertEqual(await self.cmd("ZRANGE", "z", "-2", "-1"), [b"two", b"three"])
        self.assertEqual(await self.cmd("ZRANGE", "z", "5", "9"), [])
        self.assertEqual(await self.cmd("ZRANGE", "missing", "0", "-1"), [])

    async def test_zrange_options(self):
        await self.seed()
        self.assertEqual(
            await self.cmd("ZRANGE", "z", "0", "1", "WITHSCORES"), [b"one", b"1", b"two", b"2"]
        )
        self.assertEqual(await self.cmd("ZRANGE", "z", "0", "1", "REV"), [b"three", b"two"])
        self.assertEqual(await self.cmd("ZREVRANGE", "z", "0", "0", "WITHSCORES"), [b"three", b"3"])
        self.assertEqual(await self.cmd("ZRANGE", "z", "(1", "+inf", "BYSCORE"), [b"two", b"three"])
        self.assertEqual(
            await self.cmd("ZRANGE", "z", "+inf", "-inf", "BYSCORE", "REV", "LIMIT", "1", "1"),
            [b"two"],
        )
        self.assertError(await self.cmd("ZRANGE", "z", "0", "1", "LIMIT", "0", "1"), "ERR syntax error")
        self.assertError(await self.cmd("ZRANGE", "z", "0", "1", "BOGUS"), "ERR syntax error")

    async def test_scores_and_cardinality(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZCARD", "z"), 3)
        self.assertEqual(await self.cmd("ZCARD", "missing"), 0)
        self.assertEqual(await self.cmd("ZMSCORE", "z", "one", "nope", "three"), [b"1", None, b"3"])
        await self.cmd("ZADD", "z", "1.5", "half")
        self.assertEqual(await self.cmd("ZSCORE", "z", "half"), b"1.5")

    async def test_zrem_removes_empty_set(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZREM", "z", "one", "nope"), 1)
        self.assertEqual(await self.cmd("ZREM", "z", "two", "three"), 2)
        self.assertEqual(await self.cmd("EXISTS", "z"), 0)

    async def test_zincrby(self):
        self.assertEqual(await self.cmd("ZINCRBY", "z", "2", "a"), b"2")
        self.assertEqual(await self.cmd("ZINCRBY", "z", "-0.5", "a"), b"1.5")

    async def test_score_ranges(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZCOUNT", "z", "-inf", "+inf"), 3)
        self.assertEqual(await self.cmd("ZCOUNT", "z", "(1", "3"), 2)
        self.assertEqual(await self.cmd("ZRANGEBYSCORE", "z", "2", "3"), [b"two", b"three"])
        self.assertEqual(
            await self.cmd("ZRANGEBYSCORE", "z", "-inf", "+inf", "WITHSCORES", "LIMIT", "1", "1"),
            [b"two", b"2"],
        )
        self.assertError(await self.cmd("ZCOUNT", "z", "a", "b"), "ERR min or max is not a float")

    async def test_pop_min_and_max(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZPOPMIN", "z"), [b"one", b"1"])
        self.assertEqual(await self.cmd("ZPOPMAX", "z", "5"), [b"three", b"3", b"two", b"2"])
        self.assertEqual(await self.cmd("EXISTS", "z"), 0)
        self.assertEqual(await self.cmd("ZPOPMIN", "z"), [])

    async def test_remove_ranges(self):
        await self.seed()
        self.assertEqual(await self.cmd("ZREMRANGEBYRANK", "z", "0", "0"), 1)
        self.assertEqual(await self.cmd("ZREMRANGEBYSCORE", "z", "(2", "+inf"), 1)
        self.assertEqual(await self.cmd("ZRANGE", "z", "0", "-1"), [b"two"])
        self.assertEqual(await self.cmd("ZREMRANGEBYRANK", "missing", "0", "-1"), 0)

    async def test_wrong_type(self):
        await self.cmd("SET", "s", "v")
        self.assertError(await self.cmd("ZADD", "s", "1", "a"), "WRONGTYPE")
        self.assertError(await self.cmd("ZRANGE", "s", "0", "-1"), "WRONGTYPE")
