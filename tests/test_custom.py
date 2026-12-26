import importlib.util
import unittest

from tests.test_all import tags  # sets up the package path

HAVE_GI = importlib.util.find_spec("gi") is not None


@unittest.skipUnless(HAVE_GI, "needs PyGObject")
class CustomJsonTests(unittest.TestCase):
    def test_read_items(self):
        from catgirldownloader.custom import read_items

        reply = {"items": [
            {"url": "https://x/a.png", "tags": [{"name": "maid"}]},
            {"url": "https://x/b.png", "tags": next(iter(tags.BLOCKED))},
            {"file_url": "https://x/c.jpg", "preview_url": "https://x/p.jpg", "rating": "e"}]}
        self.assertEqual(read_items(reply), [{"url": "https://x/a.png", "nsfw": False},
                                             {"url": "https://x/c.jpg", "nsfw": True}])

    def test_waifu_tag_names(self):
        from catgirldownloader.suggest import read_tag_names

        reply = {"items": [{"slug": "maid"}, {"slug": "x", "isNsfw": True}], "totalCount": 2}
        self.assertEqual(read_tag_names(reply), ["maid"])
