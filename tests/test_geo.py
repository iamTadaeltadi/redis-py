import unittest

from app import geohash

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
