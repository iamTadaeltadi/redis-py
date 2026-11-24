import time

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_ARRAY, NULL_BULK, OK, RespBuilder, bulk, encode, integer
from app.store import Stream
from app.store.stream import INVALID_ID, MAX_PART, format_id, parse_id
from app.util import now_ms, parse_int


def _max_length(args, index):
    if index < len(args) and args[index] in (b"=", b"~"):
        index += 1
    if index >= len(args):
        raise RedisError(errors.SYNTAX)
    threshold = parse_int(args[index])
    if threshold < 0:
        raise RedisError("ERR The MAXLEN argument must be >= 0.")
    return threshold, index + 1


@command("xadd", -5, write=True)
def xadd(ctx, args):
    key = args[0]
    create = True
    threshold = None
    index = 1
    while index < len(args):
        option = args[index].upper()
        if option == b"NOMKSTREAM":
            create = False
            index += 1
        elif option == b"MAXLEN":
            threshold, index = _max_length(args, index + 1)
        else:
            break
    fields = args[index + 1:]
    if not fields or len(fields) % 2:
        raise errors.wrong_args("xadd")
    existing = ctx.db.read(key, Stream)
    if existing is None and not create:
        ctx.rewrite()
        return NULL_BULK
    stream = existing or Stream()
    entry_id = stream.add(args[index], fields)
    if existing is None:
        ctx.store.set(key, stream)
    else:
        ctx.store.touch(key)
    rewritten = [[b"XADD", key, format_id(entry_id)] + fields]
    if threshold is not None:
        stream.trim(threshold)
        rewritten.append([b"XTRIM", key, b"MAXLEN", b"%d" % threshold])
    ctx.rewrite(*rewritten)
    ctx.store.notify(key)
    return bulk(format_id(entry_id))


def _shift(entry_id, step):
    milliseconds, sequence = entry_id
    sequence += step
    if sequence < 0:
        milliseconds, sequence = milliseconds - 1, MAX_PART
    elif sequence > MAX_PART:
        milliseconds, sequence = milliseconds + 1, 0
    if not 0 <= milliseconds <= MAX_PART:
        raise RedisError(INVALID_ID)
    return milliseconds, sequence


def _range_bound(raw, is_end):
    exclusive = raw[:1] == b"("
    if exclusive:
        raw = raw[1:]
    if raw == b"-":
        entry_id = (0, 0)
    elif raw == b"+":
        entry_id = (MAX_PART, MAX_PART)
    else:
        entry_id = parse_id(raw, MAX_PART if is_end else 0)
    if exclusive:
        entry_id = _shift(entry_id, -1 if is_end else 1)
    return entry_id


def _write_entries(builder, entries):
    builder.array(len(entries))
    for entry_id, fields in entries:
        builder.array(2).bulk_string(format_id(entry_id))
        if fields is None:
            builder.null_array()
        else:
            builder.array_bulk_strings(fields)
    return builder


def _range(ctx, args, reverse):
    count = None
    if len(args) == 5 and args[3].upper() == b"COUNT":
        count = parse_int(args[4])
    elif len(args) != 3:
        raise RedisError(errors.SYNTAX)
    low, high = (args[2], args[1]) if reverse else (args[1], args[2])
    start, end = _range_bound(low, False), _range_bound(high, True)
    stream = ctx.db.read(args[0], Stream)
    entries = []
    if stream is not None and (count is None or count > 0):
        entries = stream.range(start, end, count, reverse)
    return _write_entries(RespBuilder(), entries).build()


@command("xrange", -4)
def xrange(ctx, args):
    return _range(ctx, args, False)


@command("xrevrange", -4)
def xrevrange(ctx, args):
    return _range(ctx, args, True)


@command("xlen", 2)
def xlen(ctx, args):
    stream = ctx.db.read(args[0], Stream)
    return integer(0 if stream is None else len(stream))


@command("xdel", -3, write=True)
def xdel(ctx, args):
    ids = [parse_id(raw) for raw in args[1:]]
    stream = ctx.db.edit(args[0], Stream)
    return integer(0 if stream is None else stream.delete(ids))


@command("xtrim", -4, write=True)
def xtrim(ctx, args):
    if args[1].upper() != b"MAXLEN":
        raise RedisError(errors.SYNTAX)
    threshold, index = _max_length(args, 2)
    if index != len(args):
        raise RedisError(errors.SYNTAX)
    stream = ctx.db.edit(args[0], Stream)
    return integer(0 if stream is None else stream.trim(threshold))

UNBALANCED = (
    "ERR Unbalanced '%s' list of streams: "
    "for each stream key an ID or '%s' must be specified."
)


def _parse_xread(args, group=False):
    count = None
    block = None
    no_ack = False
    index = 0
    while index < len(args):
        option = args[index].upper()
        if option == b"COUNT" and index + 1 < len(args):
            count = parse_int(args[index + 1])
            index += 2
        elif option == b"BLOCK" and index + 1 < len(args):
            block = parse_int(args[index + 1], "ERR timeout is not an integer or out of range")
            if block < 0:
                raise RedisError(errors.NEGATIVE_TIMEOUT)
            index += 2
        elif option == b"NOACK" and group:
            no_ack = True
            index += 1
        elif option == b"STREAMS":
            names = args[index + 1:]
            if not names or len(names) % 2:
                raise RedisError(UNBALANCED % (("xreadgroup", ">") if group else ("xread", "$")))
            half = len(names) // 2
            return count, block, no_ack, names[:half], names[half:]
        else:
            raise RedisError(errors.SYNTAX)
    raise RedisError(errors.SYNTAX)


def _cursors(ctx, keys, specs):
    cursors = []
    for key, spec in zip(keys, specs):
        stream = ctx.db.read(key, Stream)
        if spec == b"$":
            cursors.append((0, 0) if stream is None else stream.last_id)
        else:
            cursors.append(parse_id(spec))
    return cursors


def _read(ctx, keys, cursors, count):
    results = []
    for key, cursor in zip(keys, cursors):
        stream = ctx.db.read(key, Stream)
        entries = [] if stream is None else stream.after(cursor, count)
        if entries:
            results.append((key, entries))
    return results


@command("xread", -4)
async def xread(ctx, args):
    count, block, _, keys, specs = _parse_xread(args)
    cursors = _cursors(ctx, keys, specs)
    deadline = time.monotonic() + block / 1000 if block else None
    while True:
        results = _read(ctx, keys, cursors, count)
        if results:
            builder = RespBuilder().array(len(results))
            for key, entries in results:
                _write_entries(builder.array(2).bulk_string(key), entries)
            return builder.build()
        if block is None or not ctx.can_block:
            return NULL_ARRAY
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            return NULL_ARRAY
        if not await ctx.block(keys, remaining):
            return NULL_ARRAY


NO_GROUP = "NOGROUP No such consumer group '%s' for key name '%s'"
BUSY_GROUP = "BUSYGROUP Consumer Group name already exists"
MISSING_STREAM = (
    "ERR The XGROUP subcommand requires the key to exist. Note that for CREATE you may want "
    "to use the MKSTREAM option to create an empty stream automatically."
)
ENTRIES_READ = "ERR value for ENTRIESREAD must be positive or -1"


def _text(raw):
    return raw.decode("utf-8", "replace")


def _find_group(ctx, key, name):
    stream = ctx.db.read(key, Stream)
    group = None if stream is None else stream.groups.get(name)
    if group is None:
        raise RedisError(NO_GROUP % (_text(name), _text(key)))
    return stream, group


def _group_options(args, allow_make):
    make = False
    entries_read = None
    index = 0
    while index < len(args):
        option = args[index].upper()
        if option == b"MKSTREAM" and allow_make:
            make = True
            index += 1
        elif option == b"ENTRIESREAD" and index + 1 < len(args):
            entries_read = parse_int(args[index + 1], ENTRIES_READ)
            if entries_read < -1:
                raise RedisError(ENTRIES_READ)
            if entries_read == -1:
                entries_read = None
            index += 2
        else:
            raise RedisError(errors.SYNTAX)
    return make, entries_read


def _group_create(ctx, args):
    key, name, spec = args[:3]
    make, entries_read = _group_options(args[3:], True)
    stream = ctx.db.read(key, Stream)
    if stream is None and not make:
        raise RedisError(MISSING_STREAM)
    if spec == b"$":
        last_id = (0, 0) if stream is None else stream.last_id
    else:
        last_id = parse_id(spec)
    if stream is None:
        stream = Stream()
        ctx.store.set(key, stream)
    elif name in stream.groups:
        raise RedisError(BUSY_GROUP)
    else:
        ctx.store.touch(key)
    group = stream.create_group(name, last_id, entries_read)
    rewritten = [b"XGROUP", b"CREATE", key, name, format_id(last_id)]
    if make:
        rewritten.append(b"MKSTREAM")
    ctx.rewrite(rewritten + [b"ENTRIESREAD", b"%d" % group.entries_read])
    return OK


def _group_set_id(ctx, args):
    key, name, spec = args[:3]
    _, entries_read = _group_options(args[3:], False)
    stream, group = _find_group(ctx, key, name)
    group.last_id = stream.last_id if spec == b"$" else parse_id(spec)
    if entries_read is None:
        entries_read = stream.entries_added - stream.count_after(group.last_id)
    group.entries_read = entries_read
    ctx.store.touch(key)
    ctx.rewrite(
        [b"XGROUP", b"SETID", key, name, format_id(group.last_id)]
        + [b"ENTRIESREAD", b"%d" % entries_read]
    )
    return OK


def _group_destroy(ctx, args):
    key, name = args
    stream = ctx.db.read(key, Stream)
    if stream is None or stream.groups.pop(name, None) is None:
        ctx.rewrite()
        return integer(0)
    ctx.store.touch(key)
    ctx.store.notify(key)
    return integer(1)


def _group_create_consumer(ctx, args):
    key, name, consumer = args
    _, group = _find_group(ctx, key, name)
    _, created = group.ensure_consumer(consumer, now_ms())
    if not created:
        ctx.rewrite()
        return integer(0)
    ctx.store.touch(key)
    return integer(1)


def _group_delete_consumer(ctx, args):
    key, name, consumer = args
    _, group = _find_group(ctx, key, name)
    ctx.store.touch(key)
    return integer(group.delete_consumer(consumer))


_GROUP_ACTIONS = {
    b"CREATE": (_group_create, 3, None),
    b"SETID": (_group_set_id, 3, None),
    b"DESTROY": (_group_destroy, 2, 2),
    b"CREATECONSUMER": (_group_create_consumer, 3, 3),
    b"DELCONSUMER": (_group_delete_consumer, 3, 3),
}


@command("xgroup", -2, write=True)
def xgroup(ctx, args):
    action = _GROUP_ACTIONS.get(args[0].upper())
    if action is None:
        raise RedisError("ERR unknown subcommand '%s'. Try XGROUP HELP." % _text(args[0]))
    handler, minimum, maximum = action
    count = len(args) - 1
    if count < minimum or (maximum is not None and count > maximum):
        raise errors.wrong_args("xgroup|%s" % _text(args[0]).lower())
    return handler(ctx, args[1:])


NO_KEY_OR_GROUP = "NOGROUP No such key '%s' or consumer group '%s'"


def _require_group(ctx, key, name):
    stream = ctx.db.read(key, Stream)
    group = None if stream is None else stream.groups.get(name)
    if group is None:
        raise RedisError(NO_KEY_OR_GROUP % (_text(key), _text(name)))
    return stream, group


def _claim_command(key, name, consumer, entry_id, pending, last_id):
    return [
        b"XCLAIM", key, name, consumer, b"0", format_id(entry_id),
        b"TIME", b"%d" % pending.delivered_at,
        b"RETRYCOUNT", b"%d" % pending.deliveries,
        b"FORCE", b"JUSTID", b"LASTID", format_id(last_id),
    ]


def _is_id(raw):
    head, separator, tail = raw.partition(b"-")
    return head.isdigit() and (not separator or tail.isdigit())


def _claim_number(raw, label, name="XCLAIM"):
    message = "ERR Invalid %s argument for %s" % (label, name)
    value = parse_int(raw, message)
    if value < 0:
        raise RedisError(message)
    return value


def _claim_options(args, now):
    when = now
    retry = None
    force = False
    just_id = False
    last_id = None
    index = 0
    while index < len(args):
        option = args[index].upper()
        if option == b"FORCE":
            force = True
            index += 1
            continue
        if option == b"JUSTID":
            just_id = True
            index += 1
            continue
        if index + 1 >= len(args):
            raise RedisError(errors.SYNTAX)
        value = args[index + 1]
        if option == b"IDLE":
            when = now - _claim_number(value, "IDLE option")
        elif option == b"TIME":
            when = _claim_number(value, "TIME option")
        elif option == b"RETRYCOUNT":
            retry = _claim_number(value, "RETRYCOUNT option")
        elif option == b"LASTID":
            last_id = parse_id(value)
        else:
            raise RedisError(errors.SYNTAX)
        index += 2
    return min(when, now), retry, force, just_id, last_id


def _write_claimed(stream, claimed, just_id):
    if just_id:
        return RespBuilder().array_bulk_strings([format_id(entry_id) for entry_id in claimed]).build()
    entries = [(entry_id, stream.get(entry_id)) for entry_id in claimed]
    return _write_entries(RespBuilder(), entries).build()


@command("xclaim", -6, write=True)
def xclaim(ctx, args):
    key, name, consumer_name = args[:3]
    now = now_ms()
    min_idle = _claim_number(args[3], "min-idle-time")
    index = 4
    while index < len(args) and _is_id(args[index]):
        index += 1
    ids = [parse_id(raw) for raw in args[4:index]]
    if not ids:
        raise RedisError(INVALID_ID)
    when, retry, force, just_id, last_id = _claim_options(args[index:], now)
    stream, group = _require_group(ctx, key, name)
    propagation = []
    consumer, created = group.ensure_consumer(consumer_name, now)
    if created:
        propagation.append([b"XGROUP", b"CREATECONSUMER", key, name, consumer_name])
    consumer.seen_at = now
    if last_id is not None and last_id > group.last_id:
        group.last_id = last_id
    claimed = []
    for entry_id in ids:
        pending = group.pending.get(entry_id)
        if stream.get(entry_id) is None:
            if pending is not None:
                group.ack(entry_id)
                propagation.append(
                    _claim_command(key, name, consumer_name, entry_id, pending, group.last_id)
                )
            continue
        if pending is None and not force:
            continue
        if pending is not None and now - pending.delivered_at < min_idle:
            continue
        deliveries = 1 if pending is None else pending.deliveries
        if retry is not None:
            deliveries = retry
        elif not just_id:
            deliveries += 1
        pending = group.deliver(entry_id, consumer, when, deliveries)
        consumer.active_at = now
        claimed.append(entry_id)
        propagation.append(_claim_command(key, name, consumer_name, entry_id, pending, group.last_id))
    if last_id is not None and not claimed:
        propagation.append(
            [b"XGROUP", b"SETID", key, name, format_id(group.last_id)]
            + [b"ENTRIESREAD", b"%d" % group.entries_read]
        )
    ctx.store.touch(key)
    ctx.rewrite(*propagation)
    return _write_claimed(stream, claimed, just_id)


NO_GROUP_READ = "NOGROUP No such key '%s' or consumer group '%s' in XREADGROUP with GROUP option"
DOLLAR_ID = (
    "ERR The $ ID is meaningless in the context of XREADGROUP: you want to read the history of "
    "this consumer by specifying a proper ID, or use the > ID to get new messages. The $ ID would "
    "just return an empty result set."
)


def _read_group(ctx, key, name):
    stream = ctx.db.read(key, Stream)
    group = None if stream is None else stream.groups.get(name)
    if group is None:
        raise RedisError(NO_GROUP_READ % (_text(key), _text(name)))
    return stream, group


def _set_id_command(key, name, group):
    return [
        b"XGROUP", b"SETID", key, name, format_id(group.last_id),
        b"ENTRIESREAD", b"%d" % group.entries_read,
    ]


def _deliver_new(key, name, stream, group, consumer, count, no_ack, now, propagation):
    entries = stream.after(group.last_id, count)
    if not entries:
        return entries
    for entry_id, _ in entries:
        group.last_id = entry_id
        if no_ack:
            continue
        pending = group.deliver(entry_id, consumer, now, 1)
        propagation.append(_claim_command(key, name, consumer.name, entry_id, pending, entry_id))
    group.entries_read += len(entries)
    consumer.active_at = now
    propagation.append(_set_id_command(key, name, group))
    return entries


def _deliver_history(key, name, stream, group, consumer, cursor, count, now, propagation):
    ids = [entry_id for entry_id in group.pending_ids(consumer=consumer) if entry_id > cursor]
    entries = []
    for entry_id in ids if count is None else ids[:count]:
        pending = group.deliver(entry_id, consumer, now)
        propagation.append(
            _claim_command(key, name, consumer.name, entry_id, pending, group.last_id)
        )
        entries.append((entry_id, stream.get(entry_id)))
    return entries


@command("xreadgroup", -7, write=True)
async def xreadgroup(ctx, args):
    if args[0].upper() != b"GROUP":
        raise RedisError(errors.SYNTAX)
    name, consumer_name = args[1], args[2]
    count, block, no_ack, keys, specs = _parse_xread(args[3:], True)
    count = count if count and count > 0 else None
    cursors = []
    for key, spec in zip(keys, specs):
        _read_group(ctx, key, name)
        if spec == b"$":
            raise RedisError(DOLLAR_ID)
        cursors.append(None if spec == b">" else parse_id(spec))
    deadline = time.monotonic() + block / 1000 if block else None
    created = []
    while True:
        now = now_ms()
        delivered = []
        results = []
        for key, cursor in zip(keys, cursors):
            stream, group = _read_group(ctx, key, name)
            consumer, is_new = group.ensure_consumer(consumer_name, now)
            if is_new:
                created.append([b"XGROUP", b"CREATECONSUMER", key, name, consumer_name])
            consumer.seen_at = now
            if cursor is not None:
                history = _deliver_history(
                    key, name, stream, group, consumer, cursor, count, now, delivered
                )
                results.append((key, history))
                continue
            entries = _deliver_new(key, name, stream, group, consumer, count, no_ack, now, delivered)
            if entries:
                ctx.store.touch(key)
                results.append((key, entries))
        ctx.rewrite(*(created + delivered))
        if results:
            builder = RespBuilder().array(len(results))
            for key, entries in results:
                _write_entries(builder.array(2).bulk_string(key), entries)
            return builder.build()
        if block is None or not ctx.can_block:
            return NULL_ARRAY
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            return NULL_ARRAY
        if not await ctx.block(keys, remaining):
            return NULL_ARRAY


@command("xack", -4, write=True)
def xack(ctx, args):
    ids = [parse_id(raw) for raw in args[2:]]
    stream = ctx.db.read(args[0], Stream)
    group = None if stream is None else stream.groups.get(args[1])
    acknowledged = 0 if group is None else sum(1 for entry_id in ids if group.ack(entry_id))
    if acknowledged:
        ctx.store.touch(args[0])
    else:
        ctx.rewrite()
    return integer(acknowledged)


def _pending_summary(group):
    ids = group.pending_ids()
    if not ids:
        return RespBuilder().array(4).integer(0).null_bulk_string().null_bulk_string().null_array().build()
    owners = sorted(name for name, consumer in group.consumers.items() if consumer.pending)
    builder = RespBuilder().array(4).integer(len(ids))
    builder.bulk_string(format_id(ids[0])).bulk_string(format_id(ids[-1])).array(len(owners))
    for name in owners:
        builder.array_bulk_strings([name, b"%d" % len(group.consumers[name].pending)])
    return builder.build()


@command("xpending", -3)
def xpending(ctx, args):
    _, group = _require_group(ctx, args[0], args[1])
    rest = args[2:]
    if not rest:
        return _pending_summary(group)
    min_idle = 0
    if rest[0].upper() == b"IDLE":
        if len(rest) < 2:
            raise RedisError(errors.SYNTAX)
        min_idle = parse_int(rest[1])
        rest = rest[2:]
    if len(rest) not in (3, 4):
        raise RedisError(errors.SYNTAX)
    start, end = _range_bound(rest[0], False), _range_bound(rest[1], True)
    count = max(parse_int(rest[2]), 0)
    consumer = None
    if len(rest) == 4:
        consumer = group.consumers.get(rest[3])
        if consumer is None:
            return RespBuilder().empty_array().build()
    now = now_ms()
    rows = []
    for entry_id in group.pending_ids(start, end, consumer):
        if len(rows) >= count:
            break
        pending = group.pending[entry_id]
        idle = max(now - pending.delivered_at, 0)
        if idle >= min_idle:
            rows.append((entry_id, pending.consumer.name, idle, pending.deliveries))
    builder = RespBuilder().array(len(rows))
    for entry_id, owner, idle, deliveries in rows:
        builder.array(4).bulk_string(format_id(entry_id)).bulk_string(owner)
        builder.integer(idle).integer(deliveries)
    return builder.build()


def _autoclaim_options(args):
    count = 100
    just_id = False
    index = 0
    while index < len(args):
        option = args[index].upper()
        if option == b"JUSTID":
            just_id = True
            index += 1
        elif option == b"COUNT" and index + 1 < len(args):
            count = parse_int(args[index + 1])
            if count < 1:
                raise RedisError("ERR COUNT must be > 0")
            index += 2
        else:
            raise RedisError(errors.SYNTAX)
    return count, just_id


@command("xautoclaim", -6, write=True)
def xautoclaim(ctx, args):
    key, name, consumer_name = args[:3]
    min_idle = _claim_number(args[3], "min-idle-time", "XAUTOCLAIM")
    start = _range_bound(args[4], False)
    count, just_id = _autoclaim_options(args[5:])
    stream, group = _require_group(ctx, key, name)
    now = now_ms()
    propagation = []
    consumer, created = group.ensure_consumer(consumer_name, now)
    if created:
        propagation.append([b"XGROUP", b"CREATECONSUMER", key, name, consumer_name])
    consumer.seen_at = now
    ids = group.pending_ids(start)
    attempts = count * 10
    claimed = []
    deleted = []
    index = 0
    while index < len(ids) and attempts > 0 and len(claimed) + len(deleted) < count:
        attempts -= 1
        entry_id = ids[index]
        index += 1
        pending = group.pending[entry_id]
        if stream.get(entry_id) is None:
            group.ack(entry_id)
            deleted.append(entry_id)
        elif now - pending.delivered_at < min_idle:
            continue
        else:
            deliveries = pending.deliveries + (0 if just_id else 1)
            pending = group.deliver(entry_id, consumer, now, deliveries)
            consumer.active_at = now
            claimed.append(entry_id)
        propagation.append(_claim_command(key, name, consumer_name, entry_id, pending, group.last_id))
    next_id = ids[index] if index < len(ids) else (0, 0)
    ctx.store.touch(key)
    ctx.rewrite(*propagation)
    builder = RespBuilder().array(3).bulk_string(format_id(next_id))
    builder.raw(_write_claimed(stream, claimed, just_id))
    builder.array_bulk_strings([format_id(entry_id) for entry_id in deleted])
    return builder.build()


def _info_entry(entry):
    return None if entry is None else [format_id(entry[0]), entry[1]]


def _info_stream(ctx, args):
    if len(args) != 1:
        raise RedisError(errors.SYNTAX)
    stream = _existing_stream(ctx, args[0])
    entries = stream.entries
    return encode(
        [
            b"length", len(stream),
            b"radix-tree-keys", 1,
            b"radix-tree-nodes", 2,
            b"last-generated-id", format_id(stream.last_id),
            b"max-deleted-entry-id", format_id(stream.max_deleted_id),
            b"entries-added", stream.entries_added,
            b"recorded-first-entry-id", format_id(stream.first_id),
            b"groups", len(stream.groups),
            b"first-entry", _info_entry(entries[0] if entries else None),
            b"last-entry", _info_entry(entries[-1] if entries else None),
        ]
    )


def _info_groups(ctx, args):
    if len(args) != 1:
        raise RedisError(errors.SYNTAX)
    stream = _existing_stream(ctx, args[0])
    rows = []
    for name in sorted(stream.groups):
        group = stream.groups[name]
        rows.append(
            [
                b"name", name,
                b"consumers", len(group.consumers),
                b"pending", len(group.pending),
                b"last-delivered-id", format_id(group.last_id),
                b"entries-read", group.entries_read,
                b"lag", stream.count_after(group.last_id),
            ]
        )
    return encode(rows)


def _info_consumers(ctx, args):
    if len(args) != 2:
        raise RedisError(errors.SYNTAX)
    _existing_stream(ctx, args[0])
    _, group = _find_group(ctx, args[0], args[1])
    now = now_ms()
    rows = []
    for name in sorted(group.consumers):
        consumer = group.consumers[name]
        inactive = -1 if consumer.active_at < 0 else max(now - consumer.active_at, 0)
        rows.append(
            [
                b"name", name,
                b"pending", len(consumer.pending),
                b"idle", max(now - consumer.seen_at, 0),
                b"inactive", inactive,
            ]
        )
    return encode(rows)


def _existing_stream(ctx, key):
    stream = ctx.db.read(key, Stream)
    if stream is None:
        raise RedisError(errors.NO_SUCH_KEY)
    return stream


_INFO_ACTIONS = {b"STREAM": _info_stream, b"GROUPS": _info_groups, b"CONSUMERS": _info_consumers}


@command("xinfo", -3)
def xinfo(ctx, args):
    handler = _INFO_ACTIONS.get(args[0].upper())
    if handler is None:
        raise RedisError("ERR unknown subcommand '%s'. Try XINFO HELP." % _text(args[0]))
    return handler(ctx, args[1:])


SETID_SMALLER = "ERR The ID specified in XSETID is smaller than the target stream top item"
SETID_ADDED = "ERR The entries_added specified in XSETID is smaller than the target stream length"
SETID_DELETED = "ERR The ID specified in XSETID is smaller than the provided max_deleted_entry_id"


@command("xsetid", -3, write=True)
def xsetid(ctx, args):
    last_id = parse_id(args[1])
    entries_added = None
    max_deleted = None
    index = 2
    while index < len(args):
        option = args[index].upper()
        if index + 1 >= len(args):
            raise RedisError(errors.SYNTAX)
        if option == b"ENTRIESADDED":
            entries_added = parse_int(args[index + 1])
            if entries_added < 0:
                raise RedisError("ERR entries_added must be positive")
        elif option == b"MAXDELETEDID":
            max_deleted = parse_id(args[index + 1])
            if max_deleted > last_id:
                raise RedisError(SETID_DELETED)
        else:
            raise RedisError(errors.SYNTAX)
        index += 2
    stream = _existing_stream(ctx, args[0])
    if stream.entries and last_id < stream.entries[-1][0]:
        raise RedisError(SETID_SMALLER)
    if entries_added is not None and entries_added < len(stream):
        raise RedisError(SETID_ADDED)
    stream.last_id = last_id
    if entries_added is not None:
        stream.entries_added = entries_added
    if max_deleted is not None:
        stream.max_deleted_id = max_deleted
    ctx.store.touch(args[0])
    return OK
