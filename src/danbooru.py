import os
import time
from typing import Optional, Any

from . import tags as taglib
from .api_base import BaseDownloaderAPI
from .danbooru_api import ApiError, DanbooruClient, USER_AGENT
from .types import NSFWOption


class DanbooruDownloaderAPI(BaseDownloaderAPI):
    def __init__(self, settings=None) -> None:
        super().__init__()
        self._settings = settings
        self.client = DanbooruClient(auth=self._auth)
        self.endpoint = self.client.base
        self.error = None
        self.skip = lambda url: False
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

    def get_random_post(self, nsfw_mode: NSFWOption = NSFWOption.BLOCK_NSFW,
                        max_retries: int = 3) -> Optional[dict]:
        self.error = None
        sfw = nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value)
        try:
            server, local = self.build_query(nsfw_mode)
            for _ in range(max_retries):
                params = {"random": "true", "limit": 200 if local else 20}
                if server:
                    params["tags"] = " ".join(server)
                posts = self.client.get("/posts.json", params, ttl=0)
                good = [p for p in posts
                        if taglib.post_allowed(p, sfw) and taglib.post_matches(p, local)]
                if good:
                    self.info = taglib.pick(good, self.skip)
                    return self.info
                if not posts:
                    break
            self.error = "No image matches these tags."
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

    def open_settings_window(self, parent: Any) -> None:
        """The gear button opens the inline tag editor of the main window."""
        from gi.repository import Gtk

        popover = parent.get_ancestor(Gtk.Popover)
        window = parent.get_root()
        if popover:
            popover.popdown()
        window.show_tag_editor("danbooru")
