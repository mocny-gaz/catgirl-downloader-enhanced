"""Tag parsing and Danbooru query rules. No GTK and no network here."""
import base64
import fnmatch
import random
import re

CATEGORIES = {0: "General", 1: "Artist", 3: "Copyright", 4: "Character", 5: "Meta"}
TAG_LIMIT = 2  # searchable tags Danbooru allows for anonymous and member accounts
FREE_METATAGS = frozenset(
    "status rating limit is id date age filesize filetype parent child md5 width height "
    "duration mpixels ratio score upvote downvotes favcount embedded tagcount pixiv_id pixiv".split())
METATAGS = FREE_METATAGS | frozenset(
    "order ordfav ordvote ordfavgroup ordpool random user approver commenter noter fav pool "
    "favgroup source gentags arttags chartags copytags metatags has upvotes".split())
# Upstream's censored tags. Never accepted, suggested or displayed.
BLOCKED = frozenset(base64.b64decode(t).decode() for t in (b"bG9saQ==", b"c2hvdGE="))
# Posts with these are skipped whenever the rating is not "general".
MINOR = frozenset("child female_child male_child toddler baby aged_down".split())
IMAGE_EXTENSIONS = frozenset(("jpg", "jpeg", "png", "gif", "webp"))


def _split_prefix(text):
    """Split the -/~ operator from a tag. "-_-" style emoticons keep their dash."""
    text = text.strip()
    if len(text) > 1 and text[0] in "-~" and text[1] != "_":
        return text[0], text[1:]
    return "", text


def normalize(text):
    """Turn one comma separated piece into one Danbooru tag."""
    prefix, body = _split_prefix(text)
    body = re.sub("_{2,}", "_", "_".join(body.lower().split())).strip("_")
    return prefix + body if body else ""


def is_metatag(word):
    name, colon, _ = word.lstrip("-~").partition(":")
    return bool(colon) and name.lower() in METATAGS


def parse(text):
    """Commas and newlines separate tags. Spaces stay inside a tag."""
    result = []
    for piece in re.split(r"[,\n\r\u3001\uff0c]+", text):
        words = []
        for word in piece.split() + [None]:
            if word is not None and not is_metatag(word):
                words.append(word)
                continue
            result.append(normalize(" ".join(words)))
            words = []
            if word:
                name, _, value = word.partition(":")
                result.append(f"{name.lower()}:{value}")
    return list(dict.fromkeys(t for t in result if t))


def is_blocked(tag):
    if tag.startswith("-"):
        return False  # excluding a censored tag is fine
    name = tag.lstrip("~").lower()
    return name in BLOCKED or ("*" in name and any(fnmatch.fnmatchcase(b, name) for b in BLOCKED))


def merge(current, new, at=None):
    """Insert new tags (or replace position `at`). Returns (tags, added, rejected, duplicates)."""
    kept = [t for i, t in enumerate(current) if i != at]
    added, rejected, duplicates = [], [], []
    for tag in new:
        if is_blocked(tag):
            rejected.append(tag)
        elif tag in kept or tag in added:
            duplicates.append(tag)
        else:
            added.append(tag)
    if at is not None and not added:  # never drop the original
        return list(current), added, rejected, duplicates
    position = len(kept) if at is None else min(at, len(kept))
    return kept[:position] + added + kept[position:], added, rejected, duplicates


def serialize(tags):
    return " ".join(tags)


def load(saved):
    """Read the stored space separated query (same format upstream saved)."""
    return [t for t in dict.fromkeys((saved or "").split()) if not is_blocked(t)]


def plan_query(tags, counts=None, limit=TAG_LIMIT):
    """Split tags into (sent to Danbooru, filtered on this computer)."""
    counts = counts or {}
    free = [t for t in tags if t.lstrip("-~").partition(":")[0] in FREE_METATAGS and is_metatag(t)]
    rest = [t for t in tags if t not in free]
    if len(rest) <= limit:
        return free + rest, []
    metas = [t for t in rest if is_metatag(t)]  # cannot be filtered locally
    plain = [t for t in rest if not is_metatag(t)]
    # Rarest positive tags narrow the server search the most.
    positive = sorted((t for t in plain if t[0] not in "-~" and "*" not in t),
                      key=lambda t: counts.get(t, float("inf")))
    chosen = positive[:max(0, limit - len(metas))]
    return free + metas + chosen, [t for t in plain if t not in chosen]


def post_matches(post, filters):
    """Apply the tags Danbooru did not receive: required, -excluded and ~either."""
    have = post.get("tag_string", "").split()

    def present(pattern):
        return bool(fnmatch.filter(have, pattern.replace("[", "[[]")))

    either = [t[1:] for t in filters if t.startswith("~")]
    return (all(not present(t[1:]) for t in filters if t.startswith("-"))
            and all(present(t) for t in filters if t[0] not in "-~")
            and (not either or any(present(t) for t in either)))


def post_allowed(post, sfw_only):
    have = set(post.get("tag_string", "").split())
    rating = post.get("rating")
    if have & BLOCKED or (sfw_only and rating != "g") or (rating != "g" and have & MINOR):
        return False
    return bool(post.get("file_url")) and post.get("file_ext", "jpg") in IMAGE_EXTENSIONS


def pick(posts, skip):
    """A random post, preferring one that `skip` does not reject."""
    return random.choice([p for p in posts if not skip(p["file_url"], p)] or posts)


def tags_allowed(names, nsfw):
    """Content rule for sources whose replies list tags."""
    have = {normalize(str(n)) for n in names}
    return not (have & BLOCKED or (nsfw and have & MINOR))


def wanted(value):
    """Comma separated tags of a simple source, without censored ones."""
    return [t.strip() for t in (value or "").split(",") if t.strip() and not is_blocked(normalize(t))]
