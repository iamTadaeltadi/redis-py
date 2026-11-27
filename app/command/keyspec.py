READ = "r"
WRITE = "w"
BOTH = "rw"

KEY_SPECS = {}


def _add(names, first, last, step, access):
    for name in names.split():
        KEY_SPECS.setdefault(name.encode(), []).append((first, last, step, access))


_add(
    "get getrange substr strlen ttl pttl type expiretime pexpiretime "
    "lindex llen lrange hexists hget hgetall hkeys hlen hmget hstrlen hvals "
    "scard sismember smembers smismember srandmember "
    "zcard zcount zmscore zrange zrangebyscore zrank zrevrange zrevrank zscore "
    "bitcount bitpos getbit geodist geopos geosearch xlen xrange xrevrange xpending",
    1, 1, 1, READ,
)
_add("mget exists touch watch sdiff sinter sunion", 1, -1, 1, READ)
_add(
    "set setex psetex setnx append setrange expire pexpire expireat pexpireat persist "
    "lpush rpush lpushx rpushx linsert lrem lset ltrim hdel hset hmset hsetnx "
    "sadd srem zadd zrem zremrangebyrank zremrangebyscore setbit geoadd "
    "xadd xdel xtrim xsetid xack",
    1, 1, 1, WRITE,
)
_add(
    "getset getdel getex incr decr incrby decrby incrbyfloat lpop rpop spop "
    "zpopmin zpopmax hincrby hincrbyfloat zincrby move xclaim xautoclaim",
    1, 1, 1, BOTH,
)
_add("del unlink", 1, -1, 1, WRITE)
_add("mset msetnx", 1, -1, 2, WRITE)
_add("blpop brpop", 1, -2, 1, BOTH)
_add("copy", 1, 1, 1, READ)
_add("copy", 2, 2, 1, WRITE)
_add("rename renamenx lmove rpoplpush", 1, 1, 1, BOTH)
_add("rename renamenx lmove rpoplpush", 2, 2, 1, WRITE)
_add("smove", 1, 2, 1, WRITE)
_add("sdiffstore sinterstore sunionstore", 1, 1, 1, WRITE)
_add("sdiffstore sinterstore sunionstore", 2, -1, 1, READ)
_add("bitop", 2, 2, 1, WRITE)
_add("bitop", 3, -1, 1, READ)
_add("xgroup", 2, 2, 1, WRITE)
_add("xinfo", 2, 2, 1, READ)


def _stream_keys(access, start):
    def find(args):
        for index in range(start, len(args)):
            if args[index].upper() == b"STREAMS":
                rest = args[index + 1:]
                return [(key, access) for key in rest[:len(rest) // 2]]
        return []

    return find


MOVABLE = {b"xread": _stream_keys(READ, 1), b"xreadgroup": _stream_keys(BOTH, 4)}

KEYLESS = frozenset(
    name.encode()
    for name in (
        "ping echo quit select client hello dbsize flushall flushdb keys randomkey scan swapdb "
        "discard exec multi unwatch psubscribe publish pubsub punsubscribe subscribe unsubscribe "
        "acl auth bgsave lastsave save command config info time psync replconf wait"
    ).split()
)


def keys_of(args):
    name = args[0].lower()
    finder = MOVABLE.get(name)
    if finder is not None:
        return finder(args)
    found = []
    for first, last, step, access in KEY_SPECS.get(name, ()):
        stop = last if last > 0 else len(args) + last
        found += [(args[index], access) for index in range(first, min(stop, len(args) - 1) + 1, step)]
    return found


def key_range(name):
    specs = KEY_SPECS.get(name)
    if not specs:
        return 0, 0, 0
    return specs[0][0], specs[-1][1], specs[0][2]
