"""Tags seen before, kept on disk, so suggestions appear at once and work offline."""
import os
import threading
import time

from . import tags as taglib
from .extras import _read, _write

DAY = 86400
_shared = None


class TagCache:
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        data = _read(path, {})
        self.tags = data.get("tags", {})  # name -> [category, post count]
        self.queries = data.get("queries", {})  # query -> [time, rows]
        self.popular = data.get("popular", 0)  # when the popular tags were fetched

    def fresh(self, query):
        saved = self.queries.get(query)
        return saved[1] if saved and time.time() - saved[0] < 7 * DAY else None

    def local(self, query, limit=8):
        with self.lock:
            hits = [(n, v) for n, v in self.tags.items() if n.startswith(query) or f"_{query}" in n]
        hits.sort(key=lambda hit: (not hit[0].startswith(query), -hit[1][1]))
        return [{"name": n, "category": v[0], "count": v[1], "alias": None} for n, v in hits[:limit]]

    def add(self, rows, query=None):
        with self.lock:
            for row in rows:
                if not taglib.is_blocked(row["name"]):
                    self.tags[row["name"]] = [row["category"], row["count"]]
            if query is not None:
                self.queries[query] = [time.time(), rows]

    def save(self):
        with self.lock:
            for query in sorted(self.queries, key=lambda q: self.queries[q][0])[:-500]:
                del self.queries[query]
            for name in sorted(self.tags, key=lambda n: self.tags[n][1])[:-8000]:
                del self.tags[name]
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
            except OSError:
                return
            _write(self.path, {"tags": self.tags, "queries": self.queries, "popular": self.popular})


def shared_cache():
    global _shared
    if _shared is None:
        folder = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        _shared = TagCache(os.path.join(folder, "catgirldownloader", "tags.json"))
    return _shared
