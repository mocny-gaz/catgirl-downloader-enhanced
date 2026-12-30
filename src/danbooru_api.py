"""Small Danbooru client: autocomplete, tag verification and corrections. No GTK here."""
import itertools
import os
import threading
import time
from collections import OrderedDict

import requests

from . import tags as taglib
from .net import session

DEFAULT_URL = "https://danbooru.donmai.us"
USER_AGENT = "CatgirlDownloaderEnhanced/1.2 (+https://github.com/mocny-gaz/catgirl-downloader-enhanced)"


class ApiError(Exception):
    pass


def variants(tag):
    """Spellings one small slip away from `tag`. Only real tags survive the lookup."""
    out = []
    words = tag.split("_")
    if len(words) == 1:
        out += [f"{tag[:i]}_{tag[i:]}" for i in range(1, len(tag))]
        out.append(tag.replace("-", "_"))
    else:
        out += ["".join(words), "-".join(words)]
        if len(words) <= 3:
            out += ["_".join(p) for p in itertools.permutations(words)]
    out.append(tag[:-1] if tag.endswith("s") else tag + "s")
    return [v for v in dict.fromkeys(out) if v != tag and len(v) > 1][:60]


def segments(tag):
    """Every run of words in `tag`, to detect several tags typed without commas."""
    words = tag.split("_")
    if not 2 <= len(words) <= 6:
        return []
    return ["_".join(words[i:j]) for i in range(len(words))
            for j in range(i + 1, len(words) + 1) if j - i < len(words)]


def split_tags(tag, known):
    """Fewest known tags that cover all words of `tag`, or None."""
    words = tag.split("_")
    best = {0: []}
    for end in range(1, len(words) + 1):
        options = [best[i] + ["_".join(words[i:end])] for i in range(end)
                   if i in best and "_".join(words[i:end]) in known]
        if options:
            best[end] = min(options, key=len)
    result = best.get(len(words))
    return result if result and len(result) > 1 else None


class DanbooruClient:
    def __init__(self, auth=None, base=None, interval=0.2, cache=None):
        self.disk = cache  # TagCache or None
        self.base = (base or os.environ.get("CATGIRL_DANBOORU_URL") or DEFAULT_URL).rstrip("/")
        self.auth = auth or (lambda: None)  # returns (login, api_key) or None
        self.interval = interval  # Danbooru allows bursts, so stay well under 10 requests/s
        self._cache = OrderedDict()
        self._lock = threading.Lock()
        self._next = self._blocked_until = 0.0

    def get(self, path, params, ttl=600, urgent=False):
        auth = self.auth()
        key = (path, tuple(sorted(params.items())), auth)
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                return hit[1]
            now = time.monotonic()
            if now < self._blocked_until:
                raise ApiError("Danbooru rate limit reached. Try again in a moment.")
            wait = 0.0 if urgent else max(0.0, self._next - now)  # typing never queues
            self._next = now + wait + self.interval
        time.sleep(wait)
        try:
            response = session.get(self.base + path, params=params, auth=auth, timeout=10,
                                    headers={"User-Agent": USER_AGENT})
            if response.status_code == 429:
                retry = response.headers.get("Retry-After", "")
                self._blocked_until = time.monotonic() + (int(retry) if retry.isdigit() else 5)
                raise ApiError("Danbooru rate limit reached. Try again in a moment.")
            if response.status_code == 401:
                raise ApiError("Danbooru rejected your username or API key.")
            if response.status_code != 200:
                try:
                    detail = response.json().get("message")
                except (ValueError, AttributeError):
                    detail = None
                raise ApiError(f"Danbooru error {response.status_code}: {detail or 'request refused'}")
            data = response.json()
        except requests.RequestException:
            raise ApiError("Cannot reach Danbooru. Check your connection.") from None
        except ValueError:
            raise ApiError("Danbooru sent an unreadable reply.") from None
        if ttl:
            with self._lock:
                self._cache[key] = (time.monotonic(), data)
                while len(self._cache) > 256:
                    self._cache.popitem(last=False)
        return data

    def instant(self, query):
        """Matches from the tags already on this computer."""
        return self.disk.local(query) if self.disk else []

    def warm(self):
        """Open the connection early. Every two weeks also save the popular tags."""
        if not self.disk:
            return
        if time.time() - self.disk.popular < 14 * 86400:
            self.get("/tags.json", {"limit": 1, "only": "name"})
            return
        for category in (4, 3, 0):  # characters, series, general
            rows = self.get("/tags.json", {
                "search[order]": "count", "search[category]": category, "search[hide_empty]": "true",
                "limit": 1000, "only": "name,category,post_count"}, ttl=0)
            self.disk.add([{"name": r["name"], "category": r.get("category", 0),
                            "count": r.get("post_count", 0)} for r in rows])
        self.disk.popular = time.time()
        self.disk.save()

    def autocomplete(self, query, limit=10):
        saved = self.disk.fresh(query) if self.disk else None
        if saved is not None:
            return saved
        rows = self.get("/autocomplete.json", {
            "search[query]": query, "search[type]": "tag_query", "limit": limit}, urgent=True)
        found = [{"name": r["value"], "category": r.get("category", 0),
                  "count": r.get("post_count", 0), "alias": r.get("antecedent")}
                 for r in rows
                 if str(r.get("type", "")).startswith("tag") and not taglib.is_blocked(r["value"])]
        if self.disk:
            self.disk.add(found, query)
            self.disk.save()
        return found

    def lookup(self, names):
        """Existing, non-empty tags among `names`."""
        names = [n for n in dict.fromkeys(names) if "," not in n]
        if not names:
            return {}
        rows = self.get("/tags.json", {"search[name_comma]": ",".join(names), "limit": len(names)})
        return {r["name"]: {"name": r["name"], "category": r.get("category", 0),
                            "count": r.get("post_count", 0)}
                for r in rows if r.get("post_count", 0) > 0 and not taglib.is_blocked(r["name"])}

    def alias(self, name):
        rows = self.get("/tag_aliases.json", {
            "search[antecedent_name_comma]": name, "search[status]": "active"})
        return next((r["consequent_name"] for r in rows if r.get("antecedent_name") == name), None)

    def check(self, tag):
        """Verify one tag. Returns (state, info, suggestions); state is valid, unknown or skipped.

        A suggestion is {"tags": [...], "category": int, "count": int}, built only from
        tags that Danbooru returned."""
        prefix, name = taglib._split_prefix(tag)
        if taglib.is_metatag(tag) or "*" in name:
            return "skipped", None, []
        info = self.lookup([name]).get(name)
        if info:
            return "valid", info, []
        aliased = self.alias(name)
        spellings, parts = variants(name), segments(name)
        known = self.lookup(([aliased] if aliased else []) + spellings + parts)
        found = [aliased] if aliased in known else []
        found += sorted((s for s in spellings if s in known), key=lambda s: -known[s]["count"])
        suggestions = [self._suggestion(prefix, [known[n]]) for n in dict.fromkeys(found)]
        split = split_tags(name, known)
        if split:
            suggestions.append(self._suggestion("", [known[n] for n in split]))
        if len(suggestions) < 3:
            seen = {s["tags"][0] for s in suggestions}
            suggestions += [self._suggestion(prefix, [r]) for r in self.autocomplete(name, 5)
                            if prefix + r["name"] not in seen and r["name"] != name]
        return "unknown", None, suggestions[:4]

    @staticmethod
    def _suggestion(prefix, infos):
        return {"tags": [prefix + i["name"] for i in infos],
                "category": infos[0]["category"], "count": min(i["count"] for i in infos)}
