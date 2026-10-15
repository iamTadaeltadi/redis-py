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


@command("zrange", -4)
def zrange(ctx, args):
    if len(args) != 3:
        raise RedisError(errors.SYNTAX)
    start, end = parse_int(args[1]), parse_int(args[2])
    pairs = _rank_range(ctx.db.read(args[0], SortedSet), start, end)
    return array([member for member, _ in pairs])
