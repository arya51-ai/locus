import unittest

from locus.device import DeviceManager


class DemoDeviceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mgr = DeviceManager(demo=True)
        self.mgr.start()

    def tearDown(self) -> None:
        self.mgr.stop()

    def test_demo_starts_ready(self) -> None:
        snap = self.mgr.snapshot()
        self.assertEqual(snap["phase"], "ready")
        self.assertTrue(snap["demo"])
        self.assertFalse(snap["simulated"])

    def test_demo_set_then_clear_restores_real(self) -> None:
        set_snap = self.mgr.set_location(38.58037, -121.51341, "Sutter Health Park")
        self.assertTrue(set_snap["simulated"])
        self.assertAlmostEqual(set_snap["lat"], 38.58037)
        cleared = self.mgr.clear_location()
        self.assertFalse(cleared["simulated"])
        self.assertIsNone(cleared["lat"])
        self.assertIsNone(cleared["lon"])
        self.assertIn("Demo", cleared["detail"])


if __name__ == "__main__":
    unittest.main()
