import os
import time

import requests

from . import tags as taglib
from .api_base import BaseDownloaderAPI
from .danbooru_api import USER_AGENT
from .types import NSFWOption

RATINGS = {"general": "g", "sensitive": "s", "questionable": "q", "explicit": "e"}


class GelbooruDownloaderAPI(BaseDownloaderAPI):
    def __init__(self, settings=None) -> None:
        super().__init__()
        self._settings = settings
        self.endpoint = os.environ.get("CATGIRL_GELBOORU_URL", "https://gelbooru.com")
        self.error = None
        self.skip = lambda url: False

    def _setting(self, key):
        stored = self._settings.get_preference(key) if self._settings else None
        return stored or os.environ.get(key.upper(), "")

    def build_query(self, nsfw_mode):
        tags = taglib.load(self._setting("danbooru_tags"))  # shared with Danbooru
        either = [t[1:] for t in tags if t.startswith("~")]
        query = [t for t in tags if not t.startswith("~")]
        if either:
            query.append("{" + " ~ ".join(either) + "}" if len(either) > 1 else either[0])
        if nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value):
            query.append("rating:general")
        elif nsfw_mode in (NSFWOption.ONLY_NSFW, NSFWOption.ONLY_NSFW.value):
            query.append("rating:explicit")
        return " ".join(query + ["sort:random"] + [f"-{t}" for t in sorted(taglib.BLOCKED)])

    def get_image_url(self, nsfw_mode: NSFWOption = NSFWOption.BLOCK_NSFW):
        self.error = None
        sfw = nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value)
        params = {"page": "dapi", "s": "post", "q": "index", "json": 1, "limit": 50,
                  "tags": self.build_query(nsfw_mode)}
        user, key = self._setting("gelbooru_user_id"), self._setting("gelbooru_api_key")
        if user and key:
            params.update(user_id=user, api_key=key)
        try:
            response = requests.get(f"{self.endpoint}/index.php", params=params,
                                    headers=self.get_request_headers(), timeout=15)
            if response.status_code in (401, 403):
                self.error = "Gelbooru needs your user ID and API key. Add them in Preferences."
                return None
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError):
            self.error = "Cannot get an answer from Gelbooru."  # never print the URL: it has the key
            return None
        posts = data.get("post", []) if isinstance(data, dict) else []
        good = []
        for post in posts:
            url = post.get("file_url") or ""
            post = dict(post, tag_string=post.get("tags", ""), rating=RATINGS.get(post.get("rating"), "e"),
                        file_ext=url.rsplit(".", 1)[-1].lower())
            if taglib.post_allowed(post, sfw):
                good.append(post)
        if not good:
            self.error = "No image matches these tags."
            return None
        self.info = taglib.pick(good, self.skip)
        return self.info["file_url"]

    def get_request_headers(self):
        return {"User-Agent": USER_AGENT, "Referer": "https://gelbooru.com/"}

    def get_artist(self, info=None):
        return None

    def get_link(self, info=None):
        post_id = (info or self.info or {}).get("id")
        return f"{self.endpoint}/index.php?page=post&s=view&id={post_id}" if post_id else None

    def get_filename_suggestion(self, extension, info=None):
        name = f"gelbooru_{(info or self.info or {}).get('id') or int(time.time())}"
        return f"{name}.{extension}" if extension else name

    def open_settings_window(self, parent):
        from gi.repository import Gtk

        popover, window = parent.get_ancestor(Gtk.Popover), parent.get_root()
        if popover:
            popover.popdown()
        window.show_tag_editor("gelbooru")
