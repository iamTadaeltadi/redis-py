import math

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import EMPTY_ARRAY, NULL_ARRAY, NULL_BULK, RespBuilder, array, bulk, integer
from app.store import SortedSet
from app.util import format_float, normalize_range, parse_float, parse_int

NOT_SCORE = "ERR min or max is not a float"

_ZADD_FLAGS = frozenset([b"NX", b"XX", b"GT", b"LT", b"CH", b"INCR"])


def _score_pairs(raw):
    if not raw or len(raw) % 2:
        raise RedisError(errors.SYNTAX)
    return [(parse_float(raw[index]), raw[index + 1]) for index in range(0, len(raw), 2)]


def _apply_scores(zset, pairs, flags):
    added = changed = 0
    final = None
    for score, member in pairs:
        current = zset.list.score(member)
        if current is None:
            if b"XX" in flags:
                continue
            zset.list.insert(score, member)
            added += 1
            final = score
            continue
        if b"NX" in flags:
            continue
        if b"INCR" in flags:
            score += current
            if math.isnan(score):
                raise RedisError("ERR resulting score is not a number (NaN)")
        if b"GT" in flags and score <= current:
            continue
        if b"LT" in flags and score >= current:
            continue
        if score != current:
            zset.list.insert(score, member)
            changed += 1
        final = score
    return added, changed, final


@command("zadd", -4, write=True)
def zadd(ctx, args):
    flags = set()
    index = 1
    while index < len(args) and args[index].upper() in _ZADD_FLAGS:
        flags.add(args[index].upper())
        index += 1
    pairs = _score_pairs(args[index:])
    if b"NX" in flags and b"XX" in flags:
        raise RedisError("ERR XX and NX options at the same time are not compatible")
    if b"NX" in flags and (b"GT" in flags or b"LT" in flags) or {b"GT", b"LT"} <= flags:
        raise RedisError("ERR GT, LT, and/or NX options at the same time are not compatible")
    if b"INCR" in flags and len(pairs) != 1:
        raise RedisError("ERR INCR option supports a single increment-element pair")
    zset = ctx.db.edit(args[0], SortedSet, create=True)
    added, changed, final = _apply_scores(zset, pairs, flags)
    ctx.db.prune(args[0])
    if b"INCR" in flags:
        return bulk(None if final is None else format_float(final))
    return integer(added + changed if b"CH" in flags else added)


def _rank(ctx, args, reverse, name):
    with_score = False
    if len(args) == 3:
        if args[2].upper() != b"WITHSCORE":
            raise RedisError(errors.SYNTAX)
        with_score = True
    elif len(args) != 2:
        raise errors.wrong_args(name)
    zset = ctx.db.read(args[0], SortedSet)
    rank = None if zset is None else zset.list.rank(args[1])
    if rank is None:
        return NULL_ARRAY if with_score else NULL_BULK
    if reverse:
        rank = len(zset) - 1 - rank
    if not with_score:
        return integer(rank)
    score = format_float(zset.list.score(args[1]))
    return RespBuilder().array(2).integer(rank).bulk_string(score).build()


@command("zrank", -3)
def zrank(ctx, args):
    return _rank(ctx, args, False, "zrank")


@command("zrevrank", -3)
def zrevrank(ctx, args):
    return _rank(ctx, args, True, "zrevrank")


def _rank_range(zset, start, end, reverse=False):
    if zset is None:
        return []
    bounds = normalize_range(start, end, len(zset))
    if bounds is None:
        return []
    if not reverse:
        return zset.list.range(*bounds)
    last = len(zset) - 1
    pairs = zset.list.range(last - bounds[1], last - bounds[0])
    pairs.reverse()
    return pairs


def _score_bound(raw):
    exclusive = raw[:1] == b"("
    return parse_float(raw[1:] if exclusive else raw, NOT_SCORE), exclusive


def _score_range(zset, low, high, reverse=False, offset=0, count=None):
    minimum, min_exclusive = _score_bound(low)
    maximum, max_exclusive = _score_bound(high)
    if zset is None or offset < 0:
        return []
    pairs = zset.list.range_by_score(minimum, maximum, min_exclusive, max_exclusive)
    if reverse:
        pairs.reverse()
    if count is None or count < 0:
        return pairs[offset:]
    return pairs[offset:offset + count]


def _reply(pairs, with_scores):
    if not with_scores:
        return array([member for member, _ in pairs])
    flat = []
    for member, score in pairs:
        flat.append(member)
        flat.append(format_float(score))
    return array(flat)


def _range_options(args, allowed):
    options = {"offset": 0, "count": None}
    index = 0
    while index < len(args):
        name = args[index].upper()
        if name == b"LIMIT" and b"LIMIT" in allowed and index + 2 < len(args):
            options["offset"] = parse_int(args[index + 1])
            options["count"] = parse_int(args[index + 2])
            index += 3
            continue
        if name not in allowed or name == b"LIMIT":
            raise RedisError(errors.SYNTAX)
        options[name] = True
        index += 1
    return options


@command("zrange", -4)
def zrange(ctx, args):
    options = _range_options(args[3:], (b"BYSCORE", b"REV", b"WITHSCORES", b"LIMIT"))
    reverse = b"REV" in options
    if b"BYSCORE" in options:
        low, high = (args[2], args[1]) if reverse else (args[1], args[2])
        zset = ctx.db.read(args[0], SortedSet)
        pairs = _score_range(zset, low, high, reverse, options["offset"], options["count"])
    elif options["count"] is not None:
        raise RedisError(
            "ERR syntax error, LIMIT is only supported in combination with either BYSCORE or BYLEX"
        )
    else:
        start, end = parse_int(args[1]), parse_int(args[2])
        pairs = _rank_range(ctx.db.read(args[0], SortedSet), start, end, reverse)
    return _reply(pairs, b"WITHSCORES" in options)


@command("zrevrange", -4)
def zrevrange(ctx, args):
    options = _range_options(args[3:], (b"WITHSCORES",))
    start, end = parse_int(args[1]), parse_int(args[2])
    pairs = _rank_range(ctx.db.read(args[0], SortedSet), start, end, True)
    return _reply(pairs, b"WITHSCORES" in options)


@command("zcard", 2)
def zcard(ctx, args):
    zset = ctx.db.read(args[0], SortedSet)
    return integer(0 if zset is None else len(zset))


def _score(zset, member):
    score = None if zset is None else zset.list.score(member)
    return None if score is None else format_float(score)


@command("zscore", 3)
def zscore(ctx, args):
    return bulk(_score(ctx.db.read(args[0], SortedSet), args[1]))


@command("zmscore", -3)
def zmscore(ctx, args):
    zset = ctx.db.read(args[0], SortedSet)
    return array([_score(zset, member) for member in args[1:]])


@command("zrem", -3, write=True)
def zrem(ctx, args):
    zset = ctx.db.edit(args[0], SortedSet)
    if zset is None:
        return integer(0)
    removed = sum(1 for member in args[1:] if zset.list.delete(member))
    ctx.db.prune(args[0])
    return integer(removed)


@command("zincrby", 4, write=True)
def zincrby(ctx, args):
    delta = parse_float(args[1])
    zset = ctx.db.edit(args[0], SortedSet, create=True)
    score = (zset.list.score(args[2]) or 0.0) + delta
    if math.isnan(score):
        ctx.db.prune(args[0])
        raise RedisError("ERR resulting score is not a number (NaN)")
    zset.list.insert(score, args[2])
    return bulk(format_float(score))


@command("zcount", 4)
def zcount(ctx, args):
    return integer(len(_score_range(ctx.db.read(args[0], SortedSet), args[1], args[2])))


@command("zrangebyscore", -4)
def zrangebyscore(ctx, args):
    options = _range_options(args[3:], (b"WITHSCORES", b"LIMIT"))
    zset = ctx.db.read(args[0], SortedSet)
    pairs = _score_range(zset, args[1], args[2], False, options["offset"], options["count"])
    return _reply(pairs, b"WITHSCORES" in options)


def _pop(ctx, args, highest, name):
    if len(args) > 2:
        raise errors.wrong_args(name)
    count = parse_int(args[1]) if len(args) == 2 else 1
    zset = ctx.db.edit(args[0], SortedSet)
    if zset is None or count <= 0:
        return EMPTY_ARRAY
    pairs = _rank_range(zset, 0, count - 1, highest)
    for member, _ in pairs:
        zset.list.delete(member)
    ctx.db.prune(args[0])
    return _reply(pairs, True)


@command("zpopmin", -2, write=True)
def zpopmin(ctx, args):
    return _pop(ctx, args, False, "zpopmin")


@command("zpopmax", -2, write=True)
def zpopmax(ctx, args):
    return _pop(ctx, args, True, "zpopmax")


def _remove(ctx, key, zset, pairs):
    for member, _ in pairs:
        zset.list.delete(member)
    ctx.db.prune(key)
    return integer(len(pairs))


@command("zremrangebyrank", 4, write=True)
def zremrangebyrank(ctx, args):
    start, end = parse_int(args[1]), parse_int(args[2])
    zset = ctx.db.edit(args[0], SortedSet)
    return _remove(ctx, args[0], zset, _rank_range(zset, start, end))


@command("zremrangebyscore", 4, write=True)
def zremrangebyscore(ctx, args):
    _score_bound(args[1])
    _score_bound(args[2])
    zset = ctx.db.edit(args[0], SortedSet)
    return _remove(ctx, args[0], zset, _score_range(zset, args[1], args[2]))
