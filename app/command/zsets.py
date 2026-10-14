from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import EMPTY_ARRAY, NULL_ARRAY, NULL_BULK, RespBuilder, array, bulk, integer
from app.store import SortedSet
from app.util import format_float, normalize_range, parse_float, parse_int

NOT_SCORE = "ERR min or max is not a float"


def _score_pairs(raw):
    if not raw or len(raw) % 2:
        raise RedisError(errors.SYNTAX)
    return [(parse_float(raw[index]), raw[index + 1]) for index in range(0, len(raw), 2)]


@command("zadd", -4, write=True)
def zadd(ctx, args):
    pairs = _score_pairs(args[1:])
    zset = ctx.db.edit(args[0], SortedSet, create=True)
    return integer(sum(1 for score, member in pairs if zset.list.insert(score, member)))
