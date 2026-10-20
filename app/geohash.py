import math

MIN_LATITUDE = -85.05112878
MAX_LATITUDE = 85.05112878
MIN_LONGITUDE = -180.0
MAX_LONGITUDE = 180.0

LATITUDE_RANGE = MAX_LATITUDE - MIN_LATITUDE
LONGITUDE_RANGE = MAX_LONGITUDE - MIN_LONGITUDE

GRID = 1 << 26
EARTH_RADIUS = 6372797.560856

UNITS = {b"m": 1.0, b"km": 1000.0, b"ft": 0.3048, b"mi": 1609.34}


def valid(longitude, latitude):
    return (
        MIN_LONGITUDE <= longitude <= MAX_LONGITUDE
        and MIN_LATITUDE <= latitude <= MAX_LATITUDE
    )


def _spread(value):
    value &= 0xFFFFFFFF
    value = (value | (value << 16)) & 0x0000FFFF0000FFFF
    value = (value | (value << 8)) & 0x00FF00FF00FF00FF
    value = (value | (value << 4)) & 0x0F0F0F0F0F0F0F0F
    value = (value | (value << 2)) & 0x3333333333333333
    value = (value | (value << 1)) & 0x5555555555555555
    return value


def _compact(value):
    value &= 0x5555555555555555
    value = (value | (value >> 1)) & 0x3333333333333333
    value = (value | (value >> 2)) & 0x0F0F0F0F0F0F0F0F
    value = (value | (value >> 4)) & 0x00FF00FF00FF00FF
    value = (value | (value >> 8)) & 0x0000FFFF0000FFFF
    value = (value | (value >> 16)) & 0x00000000FFFFFFFF
    return value


def encode(latitude, longitude):
    latitude_cell = min(int(GRID * (latitude - MIN_LATITUDE) / LATITUDE_RANGE), GRID - 1)
    longitude_cell = min(int(GRID * (longitude - MIN_LONGITUDE) / LONGITUDE_RANGE), GRID - 1)
    return _spread(latitude_cell) | (_spread(longitude_cell) << 1)


def decode(code):
    latitude_cell = _compact(code)
    longitude_cell = _compact(code >> 1)
    latitude = MIN_LATITUDE + LATITUDE_RANGE * (latitude_cell + 0.5) / GRID
    longitude = MIN_LONGITUDE + LONGITUDE_RANGE * (longitude_cell + 0.5) / GRID
    return latitude, longitude


def _haversine(angle):
    return 0.5 * (1 - math.cos(angle))


def distance(latitude_a, longitude_a, latitude_b, longitude_b):
    phi_a = math.radians(latitude_a)
    phi_b = math.radians(latitude_b)
    delta = _haversine(phi_b - phi_a) + math.cos(phi_a) * math.cos(phi_b) * _haversine(
        math.radians(longitude_b - longitude_a)
    )
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(delta))
