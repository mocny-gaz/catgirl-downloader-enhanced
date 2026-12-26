"""Bookmarked images, stored next to the settings. Nothing is downloaded."""
import json
import os
import time


class Bookmarks:
    def __init__(self, directory):
        self.path = os.path.join(directory, "bookmarks.json")

    def all(self):
        try:
            with open(self.path, encoding="utf-8") as file:
                return [e for e in json.load(file)
                        if isinstance(e, dict) and e.get("url") and e.get("source")]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError):
            os.replace(self.path, self.path + ".broken")  # keep it for manual recovery
            return []

    def has(self, url):
        return any(e["url"] == url for e in self.all())

    def toggle(self, entry):
        """Add or remove by image URL. Returns True when added."""
        if self.has(entry["url"]):
            self.remove(entry["url"])
            return False
        self._save(self.all() + [dict(entry, added=time.strftime("%Y-%m-%d"))])
        return True

    def remove(self, url):
        self._save([e for e in self.all() if e["url"] != url])

    def _save(self, entries):
        with open(self.path + ".tmp", "w", encoding="utf-8") as file:
            json.dump(entries, file)
        os.replace(self.path + ".tmp", self.path)
