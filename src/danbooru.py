import os
import random
import time
from typing import Optional

from . import tags as taglib
from .api_base import BaseDownloaderAPI
from .danbooru_api import ApiError, DanbooruClient, USER_AGENT
from .tagcache import shared_cache
from .types import NSFWOption

FIELDS = "id,parent_id,md5,file_url,file_ext,rating,tag_string,tag_string_artist"


class DanbooruDownloaderAPI(BaseDownloaderAPI):
    def __init__(self, settings=None) -> None:
        super().__init__()
        self._settings = settings
        self.client = DanbooruClient(auth=self._auth, cache=shared_cache())
        self.endpoint = self.client.base
        self.error = None
        self.skip = lambda url, post=None: False
        self._pool_key, self._pool = None, []  # matching posts not shown yet
        self.tags = (settings.get_preference("danbooru_tags") if settings else "") or ""

    def _auth(self):
        def value(key, variable):
            stored = self._settings.get_preference(key) if self._settings else None
            return stored or os.environ.get(variable)

        login = value("danbooru_login", "DANBOORU_LOGIN")
        key = value("danbooru_api_key", "DANBOORU_API_KEY")
        return (login, key) if login and key else None

    def set_tags(self, tags: str) -> None:
        self.tags = tags

    def get_tags(self) -> str:
        return self.tags

    def get_request_headers(self) -> dict[str, str]:
        return {"User-Agent": USER_AGENT}

    def build_query(self, nsfw_mode):
        """Return (tags sent to Danbooru, tags filtered on this computer)."""
        tags = taglib.load(self.tags)
        counts = {}
        plain = [t for t in tags if t[0] not in "-~" and "*" not in t and not taglib.is_metatag(t)]
        if len(taglib.plan_query(tags)[1]):
            try:
                found = self.client.lookup(plain)
                counts = {t: found[t]["count"] if t in found else 0 for t in plain}
            except ApiError:
                pass
        server, local = taglib.plan_query(tags, counts)
        if nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value):
            server.append("rating:general")
        elif nsfw_mode in (NSFWOption.ONLY_NSFW, NSFWOption.ONLY_NSFW.value):
            server.append("rating:explicit")
        return server, local

    def _batch(self, server, local, sfw, tries):
        """Up to 10 matching posts from one request.

        random=true is not used: Danbooru turns it into a search term, so two tags plus
        random exceed the limit of two (error 422). A random id cursor costs nothing."""
        params = {"limit": 200 if local else 100, "only": FIELDS}
        if server:
            params["tags"] = " ".join(server)
        cursor = not any(t.lstrip("-~").startswith("order:") for t in server)
        if cursor:
            newest = self.client.get("/posts.json", {"limit": 1, "only": "id"})
            oldest = self.client.get("/posts.json", dict(params, limit=1, only="id", page="a0"), ttl=3600)
            if not newest or not oldest:
                return []
            low = oldest[0]["id"] + 1
            span = low, max(low, newest[0]["id"] + 1)  # the newest id is cached, so clamp
        seen = []  # used only when everything found was shown before
        for _ in range(tries):
            posts = []
            if cursor:
                page = f"b{random.randint(*span)}"
                posts = self.client.get("/posts.json", dict(params, page=page), ttl=0)
            if len(posts) < 20:  # a rare tag: take everything from the newest page
                posts = self.client.get("/posts.json", params, ttl=0)
            good = [p for p in posts
                    if taglib.post_allowed(p, sfw) and taglib.post_matches(p, local)]
            fresh = [p for p in good if not self.skip(p["file_url"], p)]
            if fresh:
                return random.sample(fresh, min(len(fresh), 10))
            seen = good or seen
            if not posts:
                break
        return random.sample(seen, min(len(seen), 10))

    def get_random_post(self, nsfw_mode: NSFWOption = NSFWOption.BLOCK_NSFW,
                        max_retries: int = 5) -> Optional[dict]:
        self.error = None
        sfw = nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value)
        try:
            server, local = self.build_query(nsfw_mode)
            key = (tuple(server), tuple(local), sfw)
            if key != self._pool_key or not self._pool:
                self._pool_key, self._pool = key, self._batch(server, local, sfw, max_retries)
            if not self._pool:
                self.error = "No image matches these tags."
                return None
            self.info = taglib.pick(self._pool, self.skip)
            self._pool.remove(self.info)
            return self.info
        except ApiError as error:
            self.error = str(error)
        return None

    def get_image_url(self, nsfw_mode: NSFWOption = NSFWOption.BLOCK_NSFW) -> Optional[str]:
        post = self.get_random_post(nsfw_mode)
        return post.get("file_url") if post else None

    def get_artist(self, info: Optional[dict] = None) -> Optional[str]:
        data = info or self.info
        artists = (data or {}).get("tag_string_artist", "")
        return artists.split(" ")[0] if artists else None

    def get_link(self, info: Optional[dict] = None) -> Optional[str]:
        data = info or self.info
        post_id = (data or {}).get("id")
        return f"{self.endpoint}/posts/{post_id}" if post_id else None

    def get_filename_suggestion(self, extension: Optional[str], info: Optional[dict] = None) -> str:
        data = info or self.info
        name = f"danbooru_{(data or {}).get('id') or int(time.time())}"
        return f"{name}.{extension}" if extension else name
