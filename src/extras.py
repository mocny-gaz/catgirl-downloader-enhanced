"""Viewing stats, anti-repeat history and file names. No GTK here."""
import hashlib
import json
import os
import secrets
from urllib.parse import unquote, urlparse

NAME_MODES = ("Image name", "Custom name", "Random")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp")


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(path, data):
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.replace(path + ".tmp", path)
    except OSError as error:
        print(error)


def is_nsfw(source, info):
    info = info if isinstance(info, dict) else {}
    if source in ("danbooru", "gelbooru"):
        return info.get("rating") not in ("g", "general")
    if source == "catgirl":
        return bool((info.get("images") or [info])[0].get("nsfw"))
    if source == "waifu":
        item = (info.get("items") or [info])[0]
        return bool(item.get("isNsfw", item.get("is_nsfw")))
    return bool(info.get("nsfw"))


class Stats:
    def __init__(self, directory):
        self.path = os.path.join(directory, "stats.json")
        data = _read(self.path, {})
        self.sfw, self.nsfw = int(data.get("sfw", 0)), int(data.get("nsfw", 0))

    def add(self, nsfw):
        self.nsfw, self.sfw = self.nsfw + nsfw, self.sfw + (not nsfw)
        _write(self.path, {"sfw": self.sfw, "nsfw": self.nsfw})


class History:
    """The last LIMIT images as short hashes: about 45 KB on disk, constant time lookups."""
    LIMIT = 3000

    def __init__(self, directory):
        self.path = os.path.join(directory, "history.json")
        self.items = dict.fromkeys(_read(self.path, []))

    @staticmethod
    def _key(url):
        return hashlib.blake2b(url.encode(), digest_size=6).hexdigest()

    def seen(self, url):
        return self._key(url) in self.items

    def add(self, url):
        key = self._key(url)
        self.items.pop(key, None)
        self.items[key] = None
        while len(self.items) > self.LIMIT:
            del self.items[next(iter(self.items))]
        _write(self.path, list(self.items))


def file_name(url, mode, custom, extension):
    stem, ext = os.path.splitext(unquote(urlparse(url).path).rsplit("/", 1)[-1])
    if ext.lower() not in IMAGE_EXTENSIONS:
        stem, ext = stem + ext, f".{extension or 'jpg'}"
    if mode == "Custom name":
        stem = custom
    elif mode == "Random":
        stem = secrets.token_hex(5)
    stem = "".join(c for c in stem if c.isprintable() and c not in "/\\").strip(". ")
    stem = stem.encode()[:180].decode(errors="ignore")
    return (stem or secrets.token_hex(5)) + ext
