# redis-py

A Redis-compatible in-memory data store and server implemented in Python.

The project explores Redis internals by implementing the RESP protocol, command execution,
data structures, persistence and replication from scratch. It has no third-party
dependencies and runs on the standard library `asyncio` event loop.

It started as a Python port of [Cozzytree/redis-go](https://github.com/Cozzytree/redis-go)
and keeps the same module layout, then extends it with more commands and a more complete
persistence and replication story.

## Running

Python 3.10 or newer is required.

```sh
./your_program.sh --port 6379
```

or

```sh
python3 -m app.main --port 6379 --dir /tmp/redis-data --dbfilename dump.rdb
```

Any Redis client works against it:

```sh
redis-cli -p 6379 SET greeting hello
redis-cli -p 6379 GET greeting
```

### Options

| Flag | Default | Meaning |
| --- | --- | --- |
| `--port` | `6379` | TCP port to listen on |
| `--bind` | `0.0.0.0` | Address to bind |
| `--dir` | current directory | Directory for RDB and AOF files |
| `--dbfilename` | `dump.rdb` | Snapshot file loaded at startup and written by `SAVE` |
| `--replicaof "host port"` | none | Start as a replica of the given master |
| `--appendonly yes\|no` | `no` | Enable the append only file |
| `--appenddirname` | `appendonlydir` | Directory that holds AOF files |
| `--appendfilename` | `appendonly.aof` | Base name of AOF files |
| `--appendfsync always\|everysec\|no` | `everysec` | When the AOF is flushed to disk |
| `--requirepass` | none | Password required for the default user |

## Supported commands

| Group | Commands |
| --- | --- |
| Connection | `PING` `ECHO` `QUIT` `AUTH` `HELLO` `SELECT` `CLIENT` `COMMAND` `TIME` |
| Strings | `GET` `SET` `SETNX` `SETEX` `PSETEX` `GETSET` `GETDEL` `GETEX` `MGET` `MSET` `MSETNX` `APPEND` `STRLEN` `INCR` `DECR` `INCRBY` `DECRBY` `INCRBYFLOAT` `GETRANGE` `SUBSTR` `SETRANGE` |
| Bitmaps | `SETBIT` `GETBIT` `BITCOUNT` `BITOP` `BITPOS` |
| Keys | `DEL` `UNLINK` `EXISTS` `TYPE` `KEYS` `SCAN` `RENAME` `RENAMENX` `COPY` `TOUCH` `RANDOMKEY` `DBSIZE` `FLUSHDB` `FLUSHALL` `EXPIRE` `PEXPIRE` `EXPIREAT` `PEXPIREAT` `TTL` `PTTL` `PERSIST` `EXPIRETIME` `PEXPIRETIME` |
| Lists | `LPUSH` `RPUSH` `LPUSHX` `RPUSHX` `LPOP` `RPOP` `BLPOP` `BRPOP` `LRANGE` `LLEN` `LINDEX` `LSET` `LREM` `LTRIM` `LINSERT` `LMOVE` `RPOPLPUSH` |
| Hashes | `HSET` `HGET` `HMSET` `HMGET` `HGETALL` `HDEL` `HEXISTS` `HLEN` `HKEYS` `HVALS` `HINCRBY` `HINCRBYFLOAT` `HSETNX` `HSTRLEN` |
| Sets | `SADD` `SREM` `SMEMBERS` `SCARD` `SISMEMBER` `SMISMEMBER` `SPOP` `SRANDMEMBER` `SUNION` `SINTER` `SDIFF` `SUNIONSTORE` `SINTERSTORE` `SDIFFSTORE` `SMOVE` |
| Sorted sets | `ZADD` `ZRANK` `ZREVRANK` `ZRANGE` `ZREVRANGE` `ZRANGEBYSCORE` `ZCARD` `ZSCORE` `ZMSCORE` `ZREM` `ZINCRBY` `ZCOUNT` `ZPOPMIN` `ZPOPMAX` `ZREMRANGEBYRANK` `ZREMRANGEBYSCORE` |
| Geo | `GEOADD` `GEOPOS` `GEODIST` `GEOSEARCH` |
| Streams | `XADD` `XRANGE` `XREVRANGE` `XLEN` `XDEL` `XTRIM` `XREAD` |
| Transactions | `MULTI` `EXEC` `DISCARD` `WATCH` `UNWATCH` |
| Pub/Sub | `SUBSCRIBE` `UNSUBSCRIBE` `PSUBSCRIBE` `PUNSUBSCRIBE` `PUBLISH` `PUBSUB` |
| ACL | `ACL SETUSER` `ACL GETUSER` `ACL WHOAMI` `ACL LIST` `ACL USERS` `ACL DELUSER` |
| Persistence | `SAVE` `BGSAVE` `LASTSAVE` |
| Replication | `REPLCONF` `PSYNC` `WAIT` |
| Server | `INFO` `CONFIG GET` `CONFIG SET` |

## Layout

```
app/
  main.py            entry point and argument handling
  config.py          configuration and command line parsing
  server.py          asyncio TCP server and connection loop
  client.py          per-connection state
  database.py        typed access to the keyspace and WATCH tracking
  resp/              RESP parser and reply builder
  store/             keyspace, lists, skip list sorted sets, streams
  command/           command registry, dispatcher and handlers
  pubsub.py          channel and pattern subscriptions
  acl/               users and authentication
  persistence/       RDB reader and writer, CRC-64, LZF
  aof/               append only file and manifest
  replication/       master and replica roles
tests/               unit and integration tests
```

## How it works

- **Protocol.** `app/resp/parser.py` reads RESP arrays and inline commands from an
  `asyncio.StreamReader` and counts the bytes it consumes, which replicas use to track
  their replication offset.
- **Execution.** Every command is registered with its arity and a write flag. The
  dispatcher checks authentication, subscribe mode and transaction state before calling
  the handler, then hands successful writes to the AOF and to replicas.
- **Sorted sets.** Backed by a skip list with per-level spans, so rank lookups and
  rank ranges are logarithmic.
- **Blocking commands.** `BLPOP`, `BRPOP` and `XREAD BLOCK` park on per-key waiters and
  are woken in arrival order.
- **Expiry.** Keys expire lazily on access and through a background sweep.
- **Persistence.** `SAVE` writes an RDB snapshot with a CRC-64 checksum. With
  `--appendonly yes` every write is appended to the AOF and replayed at startup.
  Commands whose result depends on time or randomness are rewritten before they are
  logged, so `SET k v EX 10` becomes `SET k v PXAT <timestamp>` and `SPOP` becomes `SREM`.
- **Replication.** A replica performs the `PING` / `REPLCONF` / `PSYNC` handshake, loads
  the snapshot it receives and then applies the command stream. `WAIT` asks replicas for
  their offsets with `REPLCONF GETACK` and returns once enough of them caught up.

## Limitations

- A single database (`SELECT 0`).
- Streams are not included in RDB snapshots. The AOF does persist them.
- RDB files written by Redis that use listpack or quicklist encodings are not readable.
- ACL rules for commands, keys and channels are accepted but not enforced.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```
