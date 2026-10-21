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


def _position(zset, member):
    score = None if zset is None else zset.list.score(member)
    return None if score is None else geohash.decode(int(score))


def _coordinate(value):
    return repr(value).encode()


@command("geopos", -2)
def geopos(ctx, args):
    zset = ctx.db.read(args[0], SortedSet)
    builder = RespBuilder().array(len(args) - 1)
    for member in args[1:]:
        position = _position(zset, member)
        if position is None:
            builder.null_array()
            continue
        latitude, longitude = position
        builder.array(2).bulk_string(_coordinate(longitude)).bulk_string(_coordinate(latitude))
    return builder.build()


def _unit(raw):
    unit = geohash.UNITS.get(raw.lower())
    if unit is None:
        raise RedisError("ERR unsupported unit provided. please use M, KM, FT, MI")
    return unit


@command("geodist", -4)
def geodist(ctx, args):
    if len(args) > 4:
        raise RedisError(errors.SYNTAX)
    unit = _unit(args[3]) if len(args) == 4 else 1.0
    zset = ctx.db.read(args[0], SortedSet)
    first = _position(zset, args[1])
    second = _position(zset, args[2])
    if first is None or second is None:
        return NULL_BULK
    meters = geohash.distance(first[0], first[1], second[0], second[1])
    return bulk(b"%.4f" % (meters / unit))


def _positive(raw):
    value = parse_float(raw)
    if value < 0:
        raise RedisError("ERR radius cannot be negative")
    return value


@command("geosearch", 8)
def geosearch(ctx, args):
    if args[1].upper() != b"FROMLONLAT" or args[4].upper() != b"BYRADIUS":
        raise RedisError(errors.SYNTAX)
    longitude, latitude = _point(args[2], args[3])
    radius = _positive(args[5]) * _unit(args[6])
    zset = ctx.db.read(args[0], SortedSet)
    if zset is None:
        return EMPTY_ARRAY
    found = []
    for member, score in zset.list:
        position = geohash.decode(int(score))
        if geohash.distance(latitude, longitude, position[0], position[1]) <= radius:
            found.append(member)
    return array(found)
