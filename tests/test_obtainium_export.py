import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from manager import FDroid, Obtanium  # noqa: E402

BASE_URL = "https://automorph.example.com"
PACKAGE = "com.example.app"


def patched_results(time_ms):
    return {
        PACKAGE: {
            "1.2.3": {
                "metadata": {"time_ms": time_ms},
                "package": {"source_version_code": 123, "patched_version_code": 123},
                "file": {
                    "file_name": "app.apk",
                    "url": f"{BASE_URL}/repo/files/{PACKAGE}/1.2.3/app.apk",
                },
                "patch": {},
            }
        }
    }


def export_app(time_ms):
    return Obtanium(BASE_URL, patched_results(time_ms)).add_package()["apps"][0]


class ObtainiumExportTest(unittest.TestCase):
    def test_enables_release_date_as_version(self):
        settings = json.loads(export_app(1_790_000_000_123)["additionalSettings"])
        self.assertIs(settings.get("releaseDateAsVersion"), True)

    def test_repatching_same_app_version_changes_latest_version(self):
        first = export_app(1_790_000_000_123)["latestVersion"]
        second = export_app(1_790_000_500_456)["latestVersion"]
        self.assertNotEqual(first, second)

    def test_latest_version_matches_what_obtainium_derives_from_the_index(self):
        # Obtainium uses the index's `added` date, in microseconds since epoch.
        results = patched_results(1_790_000_000_123)
        index = FDroid(BASE_URL, results, None).add_package()
        (version,) = index["packages"][PACKAGE]["versions"].values()
        self.assertEqual(
            export_app(1_790_000_000_123)["latestVersion"], str(version["added"] * 1000)
        )

    def test_falls_back_to_app_version_without_patch_date(self):
        # Obtainium's update check fails in this mode if there is no release date.
        # migrate_patched_json stores 0 when the date is unknown.
        for time_ms in (None, 0):
            with self.subTest(time_ms=time_ms):
                app = export_app(time_ms)
                self.assertEqual(app["latestVersion"], "1.2.3")
                self.assertNotIn(
                    "releaseDateAsVersion", json.loads(app["additionalSettings"])
                )


if __name__ == "__main__":
    unittest.main()
