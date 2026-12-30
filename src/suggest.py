"""Type ahead for the sources that take plain text."""
import threading

from gi.repository import Gdk, GLib, Gtk

from . import tags as taglib
from .net import session

KITSUNE = ("kitsune", "neko", "waifu", "husbando")
# Used only when no waifu tag list can be downloaded.
WAIFU_FALLBACK = ("waifu", "maid", "uniform", "selfies", "marin-kitagawa", "raiden-shogun",
                  "mori-calliope")
_waifu = []


def read_tag_names(data):
    """Tag names from a tags reply, whatever its nesting. Entries marked NSFW are left out."""
    if isinstance(data, dict):
        if data.get("isNsfw") or data.get("is_nsfw"):
            return []
        name = data.get("slug") or data.get("name")
        if isinstance(name, str):
            return [name]
        return [n for key, value in data.items() if key.lower() != "nsfw"
                for n in read_tag_names(value)]
    if isinstance(data, list):
        return [n for value in data for n in read_tag_names(value)]
    return [data] if isinstance(data, str) else []


def waifu_tags(endpoint):
    if not _waifu:
        for url in (endpoint.rsplit("/", 1)[0] + "/tags", "https://api.waifu.im/tags"):
            try:
                response = session.get(url, timeout=8)
                response.raise_for_status()
                _waifu.extend(dict.fromkeys(read_tag_names(response.json())))
            except Exception:
                continue
            if _waifu:
                break
    return _waifu or list(WAIFU_FALLBACK)


def provider(window, kind):
    """A function that lists completions for `part`. It runs on a worker thread."""
    if kind == "kitsune":
        return lambda part: [c for c in KITSUNE if part in c]
    if kind == "waifu":
        endpoint = window.downloaders["waifu"].endpoint
        return lambda part: [t for t in waifu_tags(endpoint)
                             if part in t.lower() and not taglib.is_blocked(t)]
    if kind == "catgirl":  # nekos.moe has no tag list, Danbooru names are close
        client = window.tag_client
        return lambda part: [r["name"].replace("_", " ") for r in
                             client.autocomplete(part.replace(" ", "_"))] if len(part) > 1 else []
    return lambda part: []


class SuggestEntry(Gtk.Box):
    """Comma separated text with suggestions for the part being typed."""

    def __init__(self, get_provider, text):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.get_provider = get_provider
        self.rows, self._request, self._timer = [], 0, 0
        self.entry = Gtk.Entry(text=text, placeholder_text="Type to see suggestions")
        self.listbox = Gtk.ListBox()
        self.listbox.add_css_class("boxed-list")
        self.scroller = Gtk.ScrolledWindow(
            child=self.listbox, visible=False, max_content_height=190,
            propagate_natural_height=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.append(self.entry)
        self.append(self.scroller)
        self._handler = self.entry.connect("changed", self._on_changed)
        self.listbox.connect("row-activated", lambda _, row: self.accept(row.get_index()))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)

    def get_text(self):
        return self.entry.get_text()

    def _part(self):
        return self.entry.get_text().rsplit(",", 1)[-1].strip().lower()

    def hide_suggestions(self):
        self._request += 1
        self._show(self._request, [])

    def _on_changed(self, _entry):
        self.hide_suggestions()
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(120, self._fetch) if self._part() else 0

    def _fetch(self):
        self._timer = 0
        fetch, part, request = self.get_provider(), self._part(), self._request

        def work():
            try:
                found = sorted((n for n in fetch(part) if n.lower() != part),
                               key=lambda n: not n.lower().startswith(part))[:8]
            except Exception:
                found = []
            GLib.idle_add(self._show, request, found)

        threading.Thread(target=work, daemon=True).start()
        return False

    def _show(self, request, rows):
        if request != self._request:
            return False
        while self.listbox.get_row_at_index(0):
            self.listbox.remove(self.listbox.get_row_at_index(0))
        self.rows = rows
        for name in rows:
            label = Gtk.Label(label=name, xalign=0, margin_start=8, margin_top=4, margin_bottom=4)
            self.listbox.append(Gtk.ListBoxRow(child=label, can_focus=False))
        self.scroller.set_visible(bool(rows))
        return False

    def accept(self, index):
        head = self.entry.get_text().rpartition(",")[0].rstrip()
        text = f"{head}, {self.rows[index]}" if head else self.rows[index]
        self.entry.handler_block(self._handler)
        self.entry.set_text(text)
        self.entry.handler_unblock(self._handler)
        self.hide_suggestions()
        self.entry.grab_focus()
        self.entry.set_position(-1)

    def _on_key(self, _controller, key, _code, state):
        if self.rows and key == Gdk.KEY_Tab and not state & Gdk.ModifierType.SHIFT_MASK:
            self.accept(0)
        elif self.rows and key == Gdk.KEY_Escape:
            self.hide_suggestions()
        else:
            return False
        return True
