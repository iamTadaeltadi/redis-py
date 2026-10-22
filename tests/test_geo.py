import unittest

from app import geohash
from tests.helpers import CommandTestCase

CITIES = {
    "Bangkok": (13.7220, 100.5252, 3962257306574459),
    "Beijing": (39.9075, 116.3972, 4069885364908765),
    "Berlin": (52.5244, 13.4105, 3673983964876493),
    "Copenhagen": (55.6759, 12.5655, 3685973395504349),
    "New Delhi": (28.6667, 77.2167, 3631527070936756),
    "Kathmandu": (27.7017, 85.3206, 3639507404773204),
    "London": (51.5074, -0.1278, 2163557714755072),
    "New York": (40.7128, -74.0060, 1791873974549446),
    "Paris": (48.8534, 2.3488, 3663832752681684),
    "Sydney": (-33.8688, 151.2093, 3252046221964352),
    "Tokyo": (35.6895, 139.6917, 4171231230197045),
    "Vienna": (48.2064, 16.3707, 3673109836391743),
}


class GeohashTests(unittest.TestCase):
    def test_encode_matches_reference_scores(self):
        for name, (latitude, longitude, score) in CITIES.items():
            self.assertEqual(geohash.encode(latitude, longitude), score, name)

    def test_decode_returns_cell_centre(self):
        for name, (latitude, longitude, score) in CITIES.items():
            decoded_latitude, decoded_longitude = geohash.decode(score)
            self.assertAlmostEqual(decoded_latitude, latitude, places=5, msg=name)
            self.assertAlmostEqual(decoded_longitude, longitude, places=5, msg=name)

    def test_scores_fit_in_a_double(self):
        score = geohash.encode(geohash.MAX_LATITUDE, geohash.MAX_LONGITUDE)
        self.assertLess(score, 1 << 52)
        self.assertEqual(int(float(score)), score)

    def test_validity_limits(self):
        self.assertTrue(geohash.valid(180, 85.05112878))
        self.assertFalse(geohash.valid(180.1, 0))
        self.assertFalse(geohash.valid(0, 86))

    def test_distance(self):
        self.assertEqual(geohash.distance(10, 20, 10, 20), 0)
        paris = CITIES["Paris"]
        london = CITIES["London"]
        meters = geohash.distance(paris[0], paris[1], london[0], london[1])
        self.assertAlmostEqual(meters / 1000, 343.5, delta=1.5)


class GeoCommandTests(CommandTestCase):
    async def seed(self):
        await self.cmd(
            "GEOADD", "geo",
            "13.361389", "38.115556", "Palermo",
            "15.087269", "37.502669", "Catania",
            "2.3488", "48.8534", "Paris",
        )

    async def test_geoadd_stores_a_sorted_set(self):
        self.assertEqual(await self.cmd("GEOADD", "geo", "2.3488", "48.8534", "Paris"), 1)
        self.assertEqual(await self.cmd("GEOADD", "geo", "2.3488", "48.8534", "Paris"), 0)
        self.assertEqual(await self.cmd("TYPE", "geo"), "zset")
        self.assertEqual(await self.cmd("ZSCORE", "geo", "Paris"), b"3663832752681684")

    async def test_geoadd_validates_coordinates(self):
        self.assertError(await self.cmd("GEOADD", "geo", "181", "0", "x"), "ERR invalid longitude,latitude pair")
        self.assertError(await self.cmd("GEOADD", "geo", "0", "86", "x"), "ERR invalid longitude,latitude pair")
        self.assertError(await self.cmd("GEOADD", "geo", "a", "0", "x"), "ERR value is not a valid float")
        self.assertError(await self.cmd("GEOADD", "geo", "0", "0", "x", "1"), "ERR syntax error")

    async def test_geopos(self):
        await self.seed()
        positions = await self.cmd("GEOPOS", "geo", "Paris", "Nowhere")
        self.assertAlmostEqual(float(positions[0][0]), 2.3488, places=5)
        self.assertAlmostEqual(float(positions[0][1]), 48.8534, places=5)
        self.assertIsNone(positions[1])
        self.assertEqual(await self.cmd("GEOPOS", "missing", "a", "b"), [None, None])

    async def test_geodist(self):
        await self.seed()
        meters = float(await self.cmd("GEODIST", "geo", "Palermo", "Catania"))
        self.assertAlmostEqual(meters, 166274.15, delta=1)
        kilometres = float(await self.cmd("GEODIST", "geo", "Palermo", "Catania", "km"))
        self.assertAlmostEqual(kilometres, 166.2742, delta=0.001)
        self.assertIsNone(await self.cmd("GEODIST", "geo", "Palermo", "Nowhere"))
        self.assertError(await self.cmd("GEODIST", "geo", "Palermo", "Catania", "yards"), "ERR unsupported unit")

    async def test_geosearch_by_radius(self):
        await self.seed()
        found = await self.cmd("GEOSEARCH", "geo", "FROMLONLAT", "15", "37", "BYRADIUS", "200", "km")
        self.assertEqual(sorted(found), [b"Catania", b"Palermo"])
        near = await self.cmd("GEOSEARCH", "geo", "FROMLONLAT", "15", "37", "BYRADIUS", "100", "km")
        self.assertEqual(near, [b"Catania"])
        self.assertEqual(
            await self.cmd("GEOSEARCH", "missing", "FROMLONLAT", "15", "37", "BYRADIUS", "1", "km"), []
        )

    async def test_geosearch_options(self):
        await self.seed()
        ordered = await self.cmd(
            "GEOSEARCH", "geo", "FROMMEMBER", "Palermo", "BYRADIUS", "200", "km", "DESC"
        )
        self.assertEqual(ordered, [b"Catania", b"Palermo"])
        nearest = await self.cmd(
            "GEOSEARCH", "geo", "FROMLONLAT", "15", "37", "BYRADIUS", "200", "km",
            "ASC", "COUNT", "1", "WITHDIST", "WITHCOORD",
        )
        self.assertEqual(nearest[0][0], b"Catania")
        self.assertAlmostEqual(float(nearest[0][1]), 56.4413, delta=0.01)
        self.assertAlmostEqual(float(nearest[0][2][0]), 15.087269, places=4)
        boxed = await self.cmd(
            "GEOSEARCH", "geo", "FROMLONLAT", "15", "37", "BYBOX", "400", "400", "km", "ASC"
        )
        self.assertEqual(boxed, [b"Catania", b"Palermo"])
        self.assertError(
            await self.cmd("GEOSEARCH", "geo", "FROMLONLAT", "15", "37", "BYRADIUS", "1", "km", "BOGUS"),
            "ERR syntax error",
        )
