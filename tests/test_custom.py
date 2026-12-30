import importlib.util
import unittest

from tests.test_all import extras, tags  # sets up the package path

HAVE_GI = importlib.util.find_spec("gi") is not None


if HAVE_GI:
    import gi

    gi.require_version("Gtk", "4.0")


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

    def test_fingerprint_survives_resize_and_jpeg(self):
        from gi.repository import GdkPixbuf
        from catgirldownloader.imageview import fingerprint

        def picture(seed):
            width, height = 400, 300
            pixels = bytearray()
            for y in range(height):
                for x in range(width):
                    value = (((x // 37) * seed + (y // 29) * 7) * 53) % 256
                    pixels += bytes((value, (value * 3) % 256, 255 - value))
            return GdkPixbuf.Pixbuf.new_from_data(
                bytes(pixels), GdkPixbuf.Colorspace.RGB, False, 8, width, height, width * 3)

        first = picture(3)
        ok, data = first.scale_simple(250, 188, GdkPixbuf.InterpType.BILINEAR).save_to_bufferv(
            "jpeg", ["quality"], ["70"])
        loader = GdkPixbuf.PixbufLoader()
        loader.write(data)
        loader.close()
        distance = lambda other: bin(fingerprint(first) ^ fingerprint(other)).count("1")
        self.assertLessEqual(distance(loader.get_pixbuf()), extras.History.NEAR)
        self.assertGreater(distance(picture(11)), extras.History.NEAR)
