import unittest

from locus.gpx import haversine_m, interpolate_route, offset_latlon, parse_gpx


GPX = """<?xml version="1.0"?>
<gpx xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="38.58037" lon="-121.51341"/>
    <trkpt lat="38.58137" lon="-121.51341"/>
  </trkseg></trk>
</gpx>
"""


class GpxTests(unittest.TestCase):
    def test_parse_track_points(self) -> None:
        points = parse_gpx(GPX)
        self.assertEqual(len(points), 2)
        self.assertAlmostEqual(points[0].lat, 38.58037)
        self.assertAlmostEqual(points[0].lon, -121.51341)

    def test_interpolate_has_wait_times(self) -> None:
        steps = interpolate_route(parse_gpx(GPX), speed_mps=10)
        self.assertEqual(len(steps), 2)
        self.assertGreater(steps[1][2], 0)

    def test_offset_moves_north(self) -> None:
        lat, lon = offset_latlon(38.58, -121.51, 111.32, 0)
        self.assertAlmostEqual(lat, 38.581, places=3)
        self.assertAlmostEqual(lon, -121.51, places=5)

    def test_haversine_same_point_is_zero(self) -> None:
        self.assertEqual(haversine_m(10, 20, 10, 20), 0)


if __name__ == "__main__":
    unittest.main()
