from app import errors, geohash
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import EMPTY_ARRAY, NULL_BULK, RespBuilder, array, bulk, integer
from app.store import SortedSet
from app.util import parse_float, parse_int


def _point(raw_longitude, raw_latitude):
    longitude, latitude = parse_float(raw_longitude), parse_float(raw_latitude)
    if not geohash.valid(longitude, latitude):
        raise errors.invalid_lon_lat(longitude, latitude)
    return longitude, latitude


@command("geoadd", -5, write=True)
def geoadd(ctx, args):
    triples = args[1:]
    if len(triples) % 3:
        raise RedisError(errors.SYNTAX)
    points = []
    for index in range(0, len(triples), 3):
        longitude, latitude = _point(triples[index], triples[index + 1])
        points.append((float(geohash.encode(latitude, longitude)), triples[index + 2]))
    zset = ctx.db.edit(args[0], SortedSet, create=True)
    return integer(sum(1 for score, member in points if zset.list.insert(score, member)))
