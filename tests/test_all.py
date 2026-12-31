import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_package = tempfile.mkdtemp()
os.symlink(ROOT / "src", Path(_package) / "catgirldownloader")
sys.path.insert(0, _package)

from catgirldownloader import extras, tags, updater  # noqa: E402
from catgirldownloader.bookmarks import Bookmarks  # noqa: E402
from catgirldownloader.danbooru import DanbooruDownloaderAPI  # noqa: E402
from catgirldownloader.presets import Presets  # noqa: E402
from catgirldownloader.danbooru_api import DanbooruClient  # noqa: E402
from catgirldownloader import gelbooru, upscale  # noqa: E402
from catgirldownloader.preload import Preloader  # noqa: E402
from catgirldownloader.tagcache import TagCache  # noqa: E402
from catgirldownloader.types import NSFWOption  # noqa: E402


class FakeDanbooru(DanbooruClient):
    TAGS = {"black_hair": 0, "hatsune_miku": 4, "2girls": 0, "cat_ears": 0, "solo": 0, "1girl": 0}

    def get(self, path, params, ttl=600, urgent=False):
        if path == "/tags.json":
            return [{"name": n, "category": self.TAGS[n], "post_count": 9}
                    for n in params["search[name_comma]"].split(",") if n in self.TAGS]
        if path == "/tag_aliases.json":
            name = params["search[antecedent_name_comma]"]
            return [{"antecedent_name": name, "consequent_name": "hatsune_miku"}] if name == "miku" else []
        return [{"type": "tag-word", "value": "black_hair", "category": 0, "post_count": 9},
                {"type": "tag", "value": next(iter(tags.BLOCKED)), "post_count": 9}]


class TagTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(tags.parse("2girl,black hair"), ["2girl", "black_hair"])
        self.assertEqual(tags.parse("1girl, hatsune miku, blue eyes"), ["1girl", "hatsune_miku", "blue_eyes"])
        self.assertEqual(tags.parse("-long hair, order:score rating:g, :d, 1girl, 1girl"),
                         ["-long_hair", "order:score", "rating:g", ":d", "1girl"])

    def test_blocked(self):
        word = next(iter(tags.BLOCKED))
        self.assertEqual(tags.merge([], [word, "~" + word, "solo"])[0], ["solo"])
        post = {"file_url": "u", "rating": "g", "tag_string": word}
        self.assertFalse(tags.post_allowed(post, False))
        self.assertFalse(tags.post_allowed(dict(post, rating="e", tag_string="child"), False))

    def test_plan(self):
        server, local = tags.plan_query(["1girl", "hatsune_miku", "blue_eyes"],
                                        {"1girl": 70, "hatsune_miku": 1, "blue_eyes": 20})
        self.assertEqual((server, local), (["hatsune_miku", "blue_eyes"], ["1girl"]))
        self.assertTrue(tags.post_matches({"tag_string": "1girl solo"}, local))

    def test_corrections(self):
        client = FakeDanbooru()
        for wrong, right in (("blackhair", ["black_hair"]), ("2girl", ["2girls"]), ("miku", ["hatsune_miku"]),
                             ("cat_ears_solo_1girl", ["cat_ears", "solo", "1girl"])):
            state, _, suggestions = client.check(wrong)
            self.assertEqual((state, suggestions[0]["tags"]), ("unknown", right), wrong)
        self.assertEqual(client.check("hatsune_miku")[0], "valid")
        self.assertEqual([r["name"] for r in client.autocomplete("bla")], ["black_hair"])


class LimitedDanbooru(FakeDanbooru):
    """Applies Danbooru's rule for anonymous accounts: two counted terms."""
    calls = 0

    def get(self, path, params, ttl=600, urgent=False):
        if path != "/posts.json":
            return super().get(path, params, ttl)
        terms = [t for t in params.get("tags", "").split()
                 if t.split(":")[0] not in tags.FREE_METATAGS]
        assert "random" not in params and len(terms) <= 2, "error 422: " + str(params)
        self.calls += 1
        return [{"id": i, "file_url": f"u{i}", "file_ext": "png", "rating": "g",
                 "tag_string": "1girl hatsune_miku blue_eyes"} for i in range(1, 41)]


class SearchTests(unittest.TestCase):
    def test_two_tags_stay_under_the_limit_and_reuse_one_batch(self):
        api = DanbooruDownloaderAPI()
        api.client = LimitedDanbooru()
        api.tags = "1girl hatsune_miku blue_eyes"
        first = api.get_image_url()
        calls = api.client.calls
        second = api.get_image_url()
        self.assertTrue(first and second and first != second, api.error)
        self.assertEqual(api.client.calls, calls)  # served from the batch


class PreloadTests(unittest.TestCase):
    def test_strict_and_loose(self):
        state = {"tags": "a", "rating": "sfw", "strict": True, "made": 0}

        def produce(source, queued):
            state["made"] += 1
            return state["tags"] + str(state["made"])

        loader = Preloader(lambda s: ((s, state["tags"]), state["rating"]), produce,
                           lambda: 3, lambda: state["strict"])

        def fill():
            loader.refill("x")
            deadline = time.time() + 5
            while len(loader.items) < 3 and time.time() < deadline:
                time.sleep(0.01)
            return "".join(item[0] for _, item in loader.items)

        self.assertEqual(fill(), "aaa")
        state["tags"] = "b"
        self.assertIsNone(loader.take("x"))  # strict: a changed tag drops all preloads
        self.assertEqual(fill(), "bbb")
        state.update(strict=False, tags="c")
        self.assertEqual(loader.take("x")[0], "b")  # loose: old ones are shown first
        self.assertEqual(fill(), "bbc")  # and only the new ones follow the tags
        state["rating"] = "nsfw"
        self.assertIsNone(loader.take("x"))  # the rating mode always drops preloads


class UpscaleTests(unittest.TestCase):
    def test_sizes(self):
        self.assertTrue(upscale.needed(600, 900, "720p"))
        self.assertFalse(upscale.needed(720, 1280, "720p"))
        self.assertFalse(upscale.needed(10, 10, "Off"))
        self.assertEqual(upscale.output_size(360, 640, "720p"), (720, 1280))

    def test_command(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        tool = folder / "tool"
        tool.write_text('#!/bin/sh\necho "$@" > "$(dirname "$0")/args"\ncp "$2" "$4"\n')
        tool.chmod(0o755)
        self.addCleanup(os.environ.pop, "CATGIRL_UPSCALER", None)
        os.environ["CATGIRL_UPSCALER"] = str(tool)
        (folder / "in.png").write_bytes(b"x")
        upscale.run(str(folder / "in.png"), str(folder / "out.png"), 400, 600, "1080p", "Fast")
        self.assertIn("-n realesr-animevideov3 -s 3", (folder / "args").read_text())
        with self.assertRaises(upscale.UpscaleError):
            upscale.run("in", "out", 1000, 20000, "4K", "Best")


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_bookmarks_stats_history(self):
        marks = Bookmarks(self.dir)
        self.assertTrue(marks.toggle({"source": "waifu", "url": "u"}))
        self.assertFalse(marks.toggle({"source": "waifu", "url": "u"}))
        extras.Stats(self.dir).add(True)
        self.assertEqual(extras.Stats(self.dir).nsfw, 1)
        extras.History(self.dir).add("u")
        self.assertTrue(extras.History(self.dir).seen("u"))

    def test_history_catches_copies(self):
        history = extras.History(self.dir)
        history.add(history.keys_of("a", {"id": 1, "md5": "x"}), 0b1111_0000_1111)
        history = extras.History(self.dir)
        self.assertTrue(history.seen(history.keys_of("b", {"id": 2, "md5": "x"})))  # same file
        self.assertTrue(history.seen(history.keys_of("c", {"id": 3, "parent_id": 1})))  # variant
        self.assertFalse(history.seen(history.keys_of("d", {"id": 4})))
        self.assertTrue(history.similar(0b1111_0000_1100))
        self.assertFalse(history.similar(int("f" * 40, 16)))

    def test_tag_cache(self):
        path = os.path.join(self.dir, "sub", "tags.json")
        cache = TagCache(path)
        cache.add([{"name": "hatsune_miku", "category": 4, "count": 9}], "hats")
        cache.save()
        again = TagCache(path)
        self.assertEqual([r["name"] for r in again.local("miku")], ["hatsune_miku"])
        self.assertEqual(again.fresh("hats")[0]["count"], 9)

    def test_gelbooru_without_key_uses_safebooru(self):
        asked = []

        class Reply:
            status_code, content = 200, b"x"

            def raise_for_status(self):
                pass

            def json(self):
                return [{"id": 7, "directory": "12", "image": "a.png", "rating": "safe", "tags": "solo"}]

        def fake_get(url, **options):
            asked.append(url)
            return Reply()

        original, gelbooru.session.get = gelbooru.session.get, fake_get
        self.addCleanup(setattr, gelbooru.session, "get", original)
        api = gelbooru.GelbooruDownloaderAPI()
        url = api.get_image_url(NSFWOption.BLOCK_NSFW)
        self.assertEqual(url, "https://safebooru.org/images/12/a.png", api.error)
        self.assertTrue(asked[0].startswith("https://safebooru.org/"))
        self.assertIn("safebooru.org", api.get_link())
        self.assertIsNone(api.get_image_url(NSFWOption.ONLY_NSFW))

    def test_presets(self):
        class Settings:
            directory = self.dir

            def get_preference(self, key):
                return "old_tag"

        presets = Presets(Settings())
        self.assertEqual(presets.get("danbooru")["value"], "old_tag")
        key = presets.save(None, "Mine", "danbooru", "solo")
        self.assertEqual(Presets(Settings()).get(key)["value"], "solo")
        presets.delete(key)
        presets.delete("danbooru")
        self.assertIsNone(presets.get(key))
        self.assertEqual(presets.get("danbooru")["value"], "")
        self.assertFalse(tags.tags_allowed([next(iter(tags.BLOCKED))], False))
        self.assertEqual(tags.wanted("maid, child, " + next(iter(tags.BLOCKED))), ["maid", "child"])

    def test_file_name(self):
        self.assertEqual(extras.file_name("https://x/a%20b.png?1", "Image name", "c", "png"), "a b.png")
        self.assertEqual(extras.file_name("https://x/image/abc", "Image name", "c", "jpg"), "abc.jpg")
        self.assertEqual(extras.file_name("https://x/a.png", "Custom name", "../me", "png"), "me.png")
        self.assertEqual(len(extras.file_name("https://x/a.png", "Random", "", "png")), 14)

    def build(self, version, extra=""):
        source = Path(self.dir) / f"src{version}"
        (source / "catgirldownloader").mkdir(parents=True)
        (source / "catgirldownloader" / "main.py").write_text("x = 1\n" + extra)
        (source / "catgirldownloader.gresource").write_text("r")
        files = {p.relative_to(source).as_posix(): updater.sha256(p) for p in source.rglob("*") if p.is_file()}
        (source / "manifest.json").write_text(json.dumps({"version": version, "files": files}))
        archive = Path(self.dir) / f"{version}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for path in source.iterdir():
                tar.add(path, arcname=path.name)
        return str(archive)

    def test_update_and_rollback(self):
        root = os.path.join(self.dir, "root")
        updater.install(self.build("1.0.0"), root)
        updater.install(self.build("1.1.0"), root)
        with self.assertRaises(updater.UpdateError):
            updater.install(self.build("1.2.0", "def broken(:\n"), root)
        self.assertEqual(updater.manifest(os.path.join(root, "current"))["version"], "1.1.0")
        self.assertEqual(updater.rollback(root), "1.0.0")

    def test_unsafe_archive(self):
        archive = os.path.join(self.dir, "bad.tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(__file__, arcname="../evil.py")
        with self.assertRaises(updater.UpdateError):
            updater.install(archive, os.path.join(self.dir, "root"))


class GitTests(unittest.TestCase):
    def test_pull_check_and_patch(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)

        def git(where, *args):
            return subprocess.run(("git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(where)) + args,
                                  check=True, capture_output=True, text=True).stdout

        git(base, "init", "-q", "-b", "main", "one")
        one, two = base / "one", base / "two"
        shutil.copy(ROOT / "compiler.py", one)
        git(one, "add", "."), git(one, "commit", "-qm", "base")
        git(base, "clone", "-q", "one", "two")
        (one / "new.txt").write_text("x\n")
        git(one, "add", "."), git(one, "commit", "-qm", "add file")
        output = subprocess.run([sys.executable, "-B", "compiler.py", "pull", "--check"], cwd=two,
                                capture_output=True, text=True, check=True).stdout
        self.assertIn("behind 1", output)
        self.assertFalse((two / "new.txt").exists())
        (base / "change.patch").write_text(git(one, "format-patch", "-1", "--stdout"))
        git(two, "apply", str(base / "change.patch"))
        self.assertTrue((two / "new.txt").exists())


if __name__ == "__main__":
    unittest.main()
