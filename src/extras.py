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
    """Recently shown images: address, file hash, parent post and a picture fingerprint.

    About 300 KB on disk. A lookup takes a few milliseconds."""
    LIMIT = 3000
    NEAR = 14  # of 256 fingerprint bits may differ between two copies of one picture

    def __init__(self, directory):
        self.path = os.path.join(directory, "history.json")
        data = _read(self.path, {}) or {"keys": _read(self.path, [])}  # 1.1.0 stored a list
        self.keys = dict.fromkeys(data.get("keys", []))
        self.prints = [int(p, 16) for p in data.get("prints", [])]

    @staticmethod
    def keys_of(url, info=None):
        post = info if isinstance(info, dict) else {}
        names = [url]
        if post.get("md5") or post.get("hash"):
            names.append(f"md5:{post.get('md5') or post.get('hash')}")
        if post.get("id"):  # a parent and its variants count as one picture
            names.append(f"post:{post.get('site')}:{post.get('parent_id') or post['id']}")
        return [hashlib.blake2b(n.encode(), digest_size=6).hexdigest() for n in names]

    def seen(self, keys):
        return any(key in self.keys for key in keys)

    def similar(self, fingerprint):
        return fingerprint is not None and any(
            bin(fingerprint ^ other).count("1") <= self.NEAR for other in self.prints)

    def add(self, keys, fingerprint=None):
        for key in keys:
            self.keys.pop(key, None)
            self.keys[key] = None
        while len(self.keys) > 3 * self.LIMIT:
            del self.keys[next(iter(self.keys))]
        if fingerprint is not None and fingerprint not in self.prints:
            self.prints = (self.prints + [fingerprint])[-self.LIMIT:]
        _write(self.path, {"keys": list(self.keys), "prints": [f"{p:x}" for p in self.prints]})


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
