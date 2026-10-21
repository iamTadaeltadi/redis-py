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


class GeoQuery:
    def __init__(self):
        self.center = None
        self.radius = None
        self.box = None
        self.unit = 1.0
        self.order = None
        self.count = None
        self.with_coord = False
        self.with_dist = False

    def match(self, latitude, longitude):
        center_latitude, center_longitude = self.center
        dist = geohash.distance(center_latitude, center_longitude, latitude, longitude)
        if self.radius is not None:
            return dist if dist <= self.radius else None
        width, height = self.box
        vertical = geohash.distance(center_latitude, center_longitude, latitude, center_longitude)
        horizontal = geohash.distance(latitude, center_longitude, latitude, longitude)
        if vertical <= height / 2 and horizontal <= width / 2:
            return dist
        return None


def _parse_query(zset, args):
    query = GeoQuery()
    index = 0
    while index < len(args):
        option = args[index].upper()
        left = len(args) - index - 1
        if option == b"FROMLONLAT" and left >= 2:
            longitude, latitude = _point(args[index + 1], args[index + 2])
            query.center = (latitude, longitude)
            index += 3
        elif option == b"FROMMEMBER" and left >= 1:
            query.center = _position(zset, args[index + 1])
            if query.center is None:
                raise RedisError("ERR could not decode requested zset member")
            index += 2
        elif option == b"BYRADIUS" and left >= 2:
            query.unit = _unit(args[index + 2])
            query.radius = _positive(args[index + 1]) * query.unit
            index += 3
        elif option == b"BYBOX" and left >= 3:
            query.unit = _unit(args[index + 3])
            width, height = _positive(args[index + 1]), _positive(args[index + 2])
            query.box = (width * query.unit, height * query.unit)
            index += 4
        elif option in (b"ASC", b"DESC"):
            query.order = option
            index += 1
        elif option == b"COUNT" and left >= 1:
            query.count = parse_int(args[index + 1])
            if query.count <= 0:
                raise RedisError("ERR COUNT must be > 0")
            index += 2
            if index < len(args) and args[index].upper() == b"ANY":
                index += 1
        elif option == b"WITHCOORD":
            query.with_coord = True
            index += 1
        elif option == b"WITHDIST":
            query.with_dist = True
            index += 1
        else:
            raise RedisError(errors.SYNTAX)
    if query.center is None:
        raise RedisError("ERR exactly one of FROMMEMBER or FROMLONLAT can be specified for GEOSEARCH")
    if (query.radius is None) == (query.box is None):
        raise RedisError("ERR exactly one of BYRADIUS and BYBOX can be specified for GEOSEARCH")
    return query


@command("geosearch", -7)
def geosearch(ctx, args):
    zset = ctx.db.read(args[0], SortedSet)
    if zset is None:
        return EMPTY_ARRAY
    query = _parse_query(zset, args[1:])
    found = []
    for member, score in zset.list:
        latitude, longitude = geohash.decode(int(score))
        dist = query.match(latitude, longitude)
        if dist is not None:
            found.append((dist, member, latitude, longitude))
    if query.order is not None or query.count is not None:
        found.sort(key=lambda item: item[0], reverse=query.order == b"DESC")
    if query.count is not None:
        found = found[:query.count]
    if not (query.with_coord or query.with_dist):
        return array([item[1] for item in found])
    builder = RespBuilder().array(len(found))
    for dist, member, latitude, longitude in found:
        builder.array(1 + query.with_dist + query.with_coord).bulk_string(member)
        if query.with_dist:
            builder.bulk_string(b"%.4f" % (dist / query.unit))
        if query.with_coord:
            builder.array(2).bulk_string(_coordinate(longitude)).bulk_string(_coordinate(latitude))
    return builder.build()
