"""Sources in the chooser: the built-in ones plus your own. No GTK here."""
import os
import time

from .extras import _read, _write

BOORUS = ("danbooru", "gelbooru")
# type: (name, site, what the value means)
TYPES = {
    "catgirl": ("Catgirl", "nekos.moe", "Optional tags, separated by commas. Empty means any image."),
    "waifu": ("Waifu", "waifu.im", "Optional tags, separated by commas. Empty means any image."),
    "danbooru": ("Danbooru", "danbooru.donmai.us", "Tags, separated by commas."),
    "gelbooru": ("Gelbooru", "gelbooru.com", "Tags, separated by commas. Without a key in Settings it uses Safebooru (SFW)."),
    "kitsune": ("Kitsune", "nekos.best", "Category: kitsune, neko, waifu or husbando."),
    "url": ("Custom URL", "your link", "A link that returns an image or JSON with image links."),
}
BUILTIN = {  # id (same as type): (description, icon)
    "catgirl": ("Generate images from nekos.moe.", "moe.nyarchlinux.catgirldownloader"),
    "waifu": ("Generate images from waifu.im.", "moe.nyarchlinux.waifudownloader"),
    "danbooru": ("Generate images from danbooru.donmai.us with custom tags.", "danbooru"),
    "gelbooru": ("Generate images from gelbooru.com with custom tags.", None),
    "kitsune": ("Generate foxgirl images from nekos.best.", None),
}


class Presets:
    def __init__(self, settings):
        self.settings = settings
        self.path = os.path.join(settings.directory, "presets.json")
        self.data = _read(self.path, {})

    def get(self, key):
        saved, builtin = self.data.get(key, {}), BUILTIN.get(key)
        kind = key if builtin else saved.get("type")
        if kind not in TYPES:
            return None
        old = self.settings.get_preference("danbooru_tags") if kind in BOORUS and builtin else ""
        value = saved.get("value", old or "")
        return {"id": key, "type": kind, "value": value, "custom": not builtin,
                "name": saved.get("name") or TYPES[kind][0],
                "description": builtin[0] if builtin else f"{TYPES[kind][1]}: {value}"[:60],
                "icon": builtin[1] if builtin else None}

    def all(self):
        keys = list(BUILTIN) + [k for k in self.data if k not in BUILTIN]
        return [preset for preset in map(self.get, keys) if preset]

    def save(self, key, name, kind, value):
        key = key or f"custom-{time.time_ns():x}"
        self.data[key] = {"name": name, "type": kind, "value": value}
        _write(self.path, self.data)
        return key

    def delete(self, key):
        """Remove a custom source, or reset a built-in one."""
        if key in BUILTIN:
            self.data[key] = {"value": ""}
        else:
            self.data.pop(key, None)
        _write(self.path, self.data)
