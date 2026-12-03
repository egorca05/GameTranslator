import json
import unittest

from translator.updates import RELEASES_PAGE, newer_release, version_key


class UpdateTests(unittest.TestCase):
    def test_versions_compare_numerically(self):
        self.assertGreater(version_key("v0.10.0"), version_key("v0.9.12"))
        self.assertEqual(version_key("v0.7"), version_key("0.7.0"))

    def test_newer_release_opens_only_the_official_repository(self):
        release = newer_release(json.dumps({
            "tag_name": "v0.8.1", "html_url": "https://example.com/untrusted",
        }).encode(), installed="0.7.0")
        self.assertEqual(release.version, "0.8.1")
        self.assertEqual(release.url, f"{RELEASES_PAGE}/tag/v0.8.1")

    def test_older_current_and_preview_releases_are_ignored(self):
        for metadata in ({"tag_name": "v0.6.0"}, {"tag_name": "v0.7"},
                         {"tag_name": "v1.0.0-rc1", "prerelease": True},
                         {"tag_name": "v1.0.0", "draft": True}):
            with self.subTest(metadata=metadata):
                self.assertIsNone(newer_release(json.dumps(metadata).encode(), installed="0.7.0"))

    def test_invalid_metadata_is_rejected(self):
        for payload in (b"[]", b"not JSON", b'{"tag_name": "../../elsewhere"}', b'{"tag_name": 7}'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                newer_release(payload, installed="0.7.0")
