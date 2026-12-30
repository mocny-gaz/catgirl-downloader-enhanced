"""A user supplied link that returns an image, or JSON containing image links."""
import re
import time
from urllib.parse import unquote

import requests

from . import tags as taglib
from .api_base import BaseDownloaderAPI
from .danbooru_api import USER_AGENT
from .extras import IMAGE_EXTENSIONS
from .types import NSFWOption
from .net import session


def _walk(value, key=""):
    if isinstance(value, dict):
        for name, child in value.items():
            yield from _walk(child, name.lower() if "tag" not in key else key)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child, key)
    else:
        yield key, value


def read_items(data):
    """Turn any JSON reply into [{"url", "nsfw"}], leaving out blocked content."""
    if isinstance(data, dict):
        data = next((data[k] for k in ("items", "images", "results", "posts", "post", "data")
                     if isinstance(data.get(k), list)), [data])
    found = []
    for item in data if isinstance(data, list) else []:
        urls, names, nsfw = [], [], False
        for key, value in _walk(item):
            if "tag" in key and isinstance(value, str):
                names += value.split() + [value]
            elif key in ("nsfw", "isnsfw", "is_nsfw"):
                nsfw |= bool(value)
            elif key == "rating":
                nsfw |= str(value).lower() not in ("g", "general", "safe")
            elif isinstance(value, str) and value.startswith(("http://", "https://")):
                extension = "." + value.split("?")[0].rsplit(".", 1)[-1].lower()
                if extension in IMAGE_EXTENSIONS and key not in ("preview_url", "sample_url", "thumbnail"):
                    urls.append((key != "file_url", value))
        if urls and taglib.tags_allowed(names, nsfw):
            found.append({"url": sorted(urls, key=lambda u: u[0])[0][1], "nsfw": nsfw})
    return found


class CustomDownloaderAPI(BaseDownloaderAPI):
    def __init__(self, settings=None) -> None:
        super().__init__()
        self.tags = ""  # holds the link
        self.error = None
        self.skip = lambda url, post=None: False

    def get_image_url(self, nsfw_mode: NSFWOption = NSFWOption.BLOCK_NSFW):
        self.error, url = None, self.tags.strip()
        sfw = nsfw_mode in (NSFWOption.BLOCK_NSFW, NSFWOption.BLOCK_NSFW.value)
        if not url.startswith(("http://", "https://")) \
                or set(re.split(r"[^a-z]+", unquote(url).lower())) & taglib.BLOCKED:
            self.error = "This source needs a valid and allowed http link."
            return None
        try:
            with session.get(url, headers=self.get_request_headers(), timeout=15, stream=True) as reply:
                reply.raise_for_status()
                if reply.headers.get("Content-Type", "").startswith("image/"):
                    self.info = {"url": reply.url, "nsfw": False}
                    return reply.url
                items = read_items(reply.json())
        except (requests.RequestException, ValueError):
            self.error = "This link did not return an image or JSON."
            return None
        items = [i for i in items if not (sfw and i["nsfw"])]
        if not items:
            self.error = "No allowed image in the reply."
            return None
        fresh = [i for i in items if not self.skip(i["url"])] or items
        self.info = fresh[0] if len(fresh) == 1 else fresh[time.time_ns() % len(fresh)]
        return self.info["url"]

    def get_request_headers(self):
        return {"User-Agent": USER_AGENT}

    def get_artist(self, info=None):
        return None

    def get_link(self, info=None):
        return (info or self.info or {}).get("url")

    def get_filename_suggestion(self, extension, info=None):
        name = f"custom_{int(time.time())}"
        return f"{name}.{extension}" if extension else name
