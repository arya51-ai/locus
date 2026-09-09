import tempfile
import unittest
from pathlib import Path

from locus import places


class PlacesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self._old = (places.DATA, places.PLACES_PATH, places.LAST_PATH)
        places.DATA = root
        places.PLACES_PATH = root / "places.json"
        places.LAST_PATH = root / "last.json"

    def tearDown(self) -> None:
        places.DATA, places.PLACES_PATH, places.LAST_PATH = self._old
        self.tmp.cleanup()

    def test_add_and_remove_place(self) -> None:
        saved = places.add_place("Sutter Health Park", 38.58037, -121.51341)
        self.assertEqual(places.list_places()[0]["name"], "Sutter Health Park")
        self.assertTrue(places.remove_place(saved["id"]))
        self.assertEqual(places.list_places(), [])

    def test_last_location_roundtrip(self) -> None:
        places.save_last(1.5, 2.5, "Pin")
        last = places.last_location()
        assert last is not None
        self.assertEqual(last["lat"], 1.5)
        self.assertEqual(last["lon"], 2.5)
        self.assertEqual(last["label"], "Pin")


if __name__ == "__main__":
    unittest.main()
