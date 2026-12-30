import os
import random
import time

import requests

from . import tags as taglib
from .api_base import BaseDownloaderAPI
from .danbooru_api import USER_AGENT
from .types import NSFWOption
from .net import session

RATINGS = {"general": "g", "safe": "g", "sensitive": "s", "questionable": "q", "explicit": "e"}


class GelbooruDownloaderAPI(BaseDownloaderAPI):
    def __init__(self, settings=None) -> None:
        super().__init__()
        self._settings = settings
        self.endpoint = os.environ.get("CATGIRL_GELBOORU_URL", "https://gelbooru.com")
        self.error = None
        self.tags = ""
        self.safebooru = os.environ.get("CATGIRL_SAFEBOORU_URL", "https://safebooru.org")
        self.skip = lambda url, post=None: False
        self._pool_key, self._pool = None, []

    def _setting(self, key):
        stored = self._settings.get_preference(key) if self._settings else None
        return stored or os.environ.get(key.upper(), "")

    def build_query(self, nsfw_mode):
        tags = taglib.load(self.tags)
        either = [t[1:] for t in tags if t.startswith("~")]
        query = [t for t in tags if not t.startswith("~")]
        if either:
            query.append("{" + " ~ ".join(either) + "}" if len(either) > 1 else either[0])
        if nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value):
            query.append("rating:general")
        elif nsfw_mode in (NSFWOption.ONLY_NSFW, NSFWOption.ONLY_NSFW.value):
            query.append("rating:explicit")
        return " ".join(query + ["sort:random"] + [f"-{t}" for t in sorted(taglib.BLOCKED)])

    def _request(self, base, query, **extra):
        params = {"page": "dapi", "s": "post", "q": "index", "json": 1, "tags": query, **extra}
        response = session.get(f"{base}/index.php", params=params,
                               headers=self.get_request_headers(base), timeout=15)
        if response.status_code in (401, 403):
            raise PermissionError
        response.raise_for_status()
        if not response.content.strip():  # these sites answer "no results" with nothing
            return []
        data = response.json()
        if isinstance(data, dict):
            return data.get("post", [])
        return data if isinstance(data, list) else []

    def _batch(self, query, sfw):
        """Up to 10 allowed posts, unseen ones first. Without a key, from Safebooru."""
        user, key = self._setting("gelbooru_user_id"), self._setting("gelbooru_api_key")
        try:
            if user and key:
                site, base = "gelbooru", self.endpoint
                rows = self._request(base, query, limit=50, user_id=user, api_key=key)
            else:  # Gelbooru's API refuses requests without a key
                site, base = "safebooru", self.safebooru
                plain = " ".join(t for t in query.split() if not t.startswith(("rating:", "sort:")))
                rows = []
                for page in (random.randint(0, 40), random.randint(0, 4), 0):
                    rows = self._request(base, plain, limit=100, pid=page)
                    if rows:
                        break
        except PermissionError:
            self.error = "Gelbooru refused the user ID and API key. Check them in Settings."
            return []
        except (requests.RequestException, ValueError):
            self.error = f"Cannot get an answer from {'Gelbooru' if user and key else 'Safebooru'}."
            return []  # never print the URL: it can hold the key
        good = []
        for post in rows:
            url = post.get("file_url") or ""  # the original file, not sample_url
            if not url and post.get("directory") is not None and post.get("image"):
                url = f"{base}/images/{post['directory']}/{post['image']}"
            post = dict(post, file_url=url, site=site, tag_string=post.get("tags", ""),
                        rating=RATINGS.get(post.get("rating"), "e"),
                        file_ext=url.rsplit(".", 1)[-1].lower())
            if taglib.post_allowed(post, sfw):
                good.append(post)
        fresh = [p for p in good if not self.skip(p["file_url"], p)] or good
        return random.sample(fresh, min(len(fresh), 10))

    def get_image_url(self, nsfw_mode: NSFWOption = NSFWOption.BLOCK_NSFW):
        self.error = None
        sfw = nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value)
        if nsfw_mode in (NSFWOption.ONLY_NSFW, NSFWOption.ONLY_NSFW.value) \
                and not (self._setting("gelbooru_user_id") and self._setting("gelbooru_api_key")):
            self.error = "Adult images need your Gelbooru key. Without it the app uses Safebooru."
            return None
        query = self.build_query(nsfw_mode)
        if query != self._pool_key or not self._pool:
            self._pool_key, self._pool = query, self._batch(query, sfw)
        if not self._pool:
            self.error = self.error or "No image matches these tags."
            return None
        self.info = taglib.pick(self._pool, self.skip)
        self._pool.remove(self.info)
        return self.info["file_url"]

    def get_request_headers(self, base=None):
        keyed = self._setting("gelbooru_user_id") and self._setting("gelbooru_api_key")
        base = base or (self.endpoint if keyed else self.safebooru)
        return {"User-Agent": USER_AGENT, "Referer": f"{base}/"}

    def get_artist(self, info=None):
        return None

    def get_link(self, info=None):
        post = info or self.info or {}
        base = self.safebooru if post.get("site") == "safebooru" else self.endpoint
        return f"{base}/index.php?page=post&s=view&id={post['id']}" if post.get("id") else None

    def get_filename_suggestion(self, extension, info=None):
        post = info or self.info or {}
        name = f"{post.get('site', 'gelbooru')}_{post.get('id') or int(time.time())}"
        return f"{name}.{extension}" if extension else name
