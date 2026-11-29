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
| `--databases` | `16` | Number of databases available to `SELECT` |

## Supported commands

| Group | Commands |
| --- | --- |
| Connection | `PING` `ECHO` `QUIT` `AUTH` `HELLO` `SELECT` `CLIENT` `COMMAND` `TIME` |
| Strings | `GET` `SET` `SETNX` `SETEX` `PSETEX` `GETSET` `GETDEL` `GETEX` `MGET` `MSET` `MSETNX` `APPEND` `STRLEN` `INCR` `DECR` `INCRBY` `DECRBY` `INCRBYFLOAT` `GETRANGE` `SUBSTR` `SETRANGE` |
| Bitmaps | `SETBIT` `GETBIT` `BITCOUNT` `BITOP` `BITPOS` |
| Keys | `DEL` `UNLINK` `EXISTS` `TYPE` `KEYS` `SCAN` `RENAME` `RENAMENX` `COPY` `MOVE` `SWAPDB` `TOUCH` `RANDOMKEY` `DBSIZE` `FLUSHDB` `FLUSHALL` `EXPIRE` `PEXPIRE` `EXPIREAT` `PEXPIREAT` `TTL` `PTTL` `PERSIST` `EXPIRETIME` `PEXPIRETIME` |
| Lists | `LPUSH` `RPUSH` `LPUSHX` `RPUSHX` `LPOP` `RPOP` `BLPOP` `BRPOP` `LRANGE` `LLEN` `LINDEX` `LSET` `LREM` `LTRIM` `LINSERT` `LMOVE` `RPOPLPUSH` |
| Hashes | `HSET` `HGET` `HMSET` `HMGET` `HGETALL` `HDEL` `HEXISTS` `HLEN` `HKEYS` `HVALS` `HINCRBY` `HINCRBYFLOAT` `HSETNX` `HSTRLEN` |
| Sets | `SADD` `SREM` `SMEMBERS` `SCARD` `SISMEMBER` `SMISMEMBER` `SPOP` `SRANDMEMBER` `SUNION` `SINTER` `SDIFF` `SUNIONSTORE` `SINTERSTORE` `SDIFFSTORE` `SMOVE` |
| Sorted sets | `ZADD` `ZRANK` `ZREVRANK` `ZRANGE` `ZREVRANGE` `ZRANGEBYSCORE` `ZCARD` `ZSCORE` `ZMSCORE` `ZREM` `ZINCRBY` `ZCOUNT` `ZPOPMIN` `ZPOPMAX` `ZREMRANGEBYRANK` `ZREMRANGEBYSCORE` |
| Geo | `GEOADD` `GEOPOS` `GEODIST` `GEOSEARCH` |
| Streams | `XADD` `XRANGE` `XREVRANGE` `XLEN` `XDEL` `XTRIM` `XREAD` `XSETID` `XINFO` |
| Consumer groups | `XGROUP` `XREADGROUP` `XACK` `XPENDING` `XCLAIM` `XAUTOCLAIM` |
| Transactions | `MULTI` `EXEC` `DISCARD` `WATCH` `UNWATCH` |
| Pub/Sub | `SUBSCRIBE` `UNSUBSCRIBE` `PSUBSCRIBE` `PUNSUBSCRIBE` `PUBLISH` `PUBSUB` |
| ACL | `ACL SETUSER` `ACL GETUSER` `ACL WHOAMI` `ACL LIST` `ACL USERS` `ACL DELUSER` `ACL CAT` `ACL DRYRUN` |
| Persistence | `SAVE` `BGSAVE` `LASTSAVE` |
| Replication | `REPLCONF` `PSYNC` `WAIT` |
| Server | `INFO` `CONFIG GET` `CONFIG SET` `COMMAND GETKEYS` |

## Layout

```
app/
  main.py            entry point and argument handling
  config.py          configuration and command line parsing
  server.py          asyncio TCP server and connection loop
  client.py          per-connection state
  database.py        typed access to the keyspace and WATCH tracking
  resp/              RESP parser and reply builder
  store/             keyspace, lists, skip list sorted sets, streams and consumer groups
  command/           command registry, dispatcher, handlers, key positions and permissions
  pubsub.py          channel and pattern subscriptions
  acl/               users, authentication and permission rules
  persistence/       RDB reader and writer, listpack codec, CRC-64, LZF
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
- **Databases.** The server holds sixteen independent keyspaces. Each connection remembers
  the one it selected, and `WATCH`, blocking commands and expiry are tracked per database.
  A `SELECT` is written to the AOF and sent to replicas whenever the database changes.
- **Sorted sets.** Backed by a skip list with per-level spans, so rank lookups and
  rank ranges are logarithmic.
- **Blocking commands.** `BLPOP`, `BRPOP`, `XREAD BLOCK` and `XREADGROUP BLOCK` park on
  per-key waiters and are woken in arrival order.
- **Consumer groups.** Each group keeps its last delivered ID and a pending entries list
  that records the owner, delivery time and delivery count of every unacknowledged entry.
  `XREADGROUP`, `XCLAIM` and `XAUTOCLAIM` are logged as absolute `XCLAIM` commands, so a
  replica or an AOF replay ends with exactly the same pending list.
- **Access control.** Users carry ordered command rules (`+get`, `-@dangerous`,
  `+config|get`), key patterns with optional read or write scope (`~cache:*`, `%R~logs:*`)
  and channel patterns (`&news.*`). The dispatcher finds the keys of each command from a
  table of key positions and answers `NOPERM` before the command runs.
- **Expiry.** Keys expire lazily on access and through a background sweep.
- **Persistence.** `SAVE` writes an RDB snapshot of every database with a CRC-64 checksum.
  Streams are stored in the Redis listpack layout together with their consumer groups, and
  the reader also understands the compact listpack, quicklist and intset encodings that
  Redis 7 writes for small hashes, lists, sets and sorted sets. With
  `--appendonly yes` every write is appended to the AOF and replayed at startup.
  Commands whose result depends on time or randomness are rewritten before they are
  logged, so `SET k v EX 10` becomes `SET k v PXAT <timestamp>` and `SPOP` becomes `SREM`.
- **Replication.** A replica performs the `PING` / `REPLCONF` / `PSYNC` handshake, loads
  the snapshot it receives and then applies the command stream. `WAIT` asks replicas for
  their offsets with `REPLCONF GETACK` and returns once enough of them caught up.

## Limitations

- RDB files written by Redis 6 or older that use ziplist or zipmap encodings are not readable.
- ACL users live in memory only: there is no ACL file, `ACL SAVE` or `ACL LOAD`, and
  selectors such as `(~key +get)` are rejected.
- `XINFO STREAM ... FULL` is not implemented.
- A replica does not forward the command stream to replicas of its own.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```
