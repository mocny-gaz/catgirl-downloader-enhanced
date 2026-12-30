"""Free form tag editor with Danbooru autocomplete and user approved corrections."""
import threading

from gi.repository import Gdk, GLib, GObject, Gtk

from . import tags as taglib
from .danbooru_api import ApiError

DEBOUNCE_MS = 120
CSS = """
.tag-editor { padding: 6px 12px; }
.tag-chip { border-radius: 99px; background: alpha(currentColor, .08); }
.tag-chip.editing { background: alpha(@accent_color, .25); }
.tag-chip button { background: none; box-shadow: none; min-height: 24px; min-width: 24px;
                   padding: 1px 6px; border-radius: 99px; font-weight: normal; }
.tag-correction { border-left: 3px solid @warning_color; padding-left: 8px; }
.tag-cat-1 { color: @error_color; }
.tag-cat-3 { color: @purple_2; }
.tag-cat-4 { color: @success_color; }
.tag-cat-5 { color: @warning_color; }
.cg-spin image { animation: cg-turn 0.8s linear infinite; }
@keyframes cg-turn { to { -gtk-icon-transform: rotate(1turn); } }
"""


def short_count(count):
    for size, unit in ((1_000_000, "M"), (1_000, "k")):
        if count >= size:
            return f"{count / size:.1f}{unit}"
    return str(count)


def _children(widget):
    child = widget.get_first_child()
    while child:
        yield child
        child = child.get_next_sibling()


def _clear(box):
    for child in list(_children(box)):
        box.remove(child)


class WrapLayout(Gtk.LayoutManager):
    """Places children left to right and wraps to the next line."""
    SPACING = 6

    def _place(self, widget, width):
        x = y = row = 0
        boxes = []
        for child in _children(widget):
            if not child.should_layout():
                continue
            size = child.get_preferred_size()[1]
            w = min(size.width, width) if width > 0 else size.width
            if x and width > 0 and x + w > width:
                x, y, row = 0, y + row + self.SPACING, 0
            boxes.append((child, x, y, w, size.height))
            x += w + self.SPACING
            row = max(row, size.height)
        return boxes, y + row

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            widest = max((c.get_preferred_size()[0].width for c in _children(widget)), default=0)
            return widest, widest, -1, -1
        height = self._place(widget, for_size)[1]
        return height, height, -1, -1

    def do_allocate(self, widget, width, height, baseline):
        for child, x, y, w, h in self._place(widget, width)[0]:
            area = Gdk.Rectangle()
            area.x, area.y, area.width, area.height = x, y, w, h
            child.size_allocate(area, -1)


def _wrap_box():
    box = Gtk.Box()
    box.set_layout_manager(WrapLayout())
    return box


_css_loaded = []


def load_css():
    if _css_loaded:
        return
    _css_loaded.append(True)
    provider = Gtk.CssProvider()
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(CSS)
    else:
        provider.load_from_data(CSS.encode())
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class TagEditor(Gtk.Box):
    def __init__(self, client, tags, on_change, on_search, action="Search"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        load_css()
        self.add_css_class("tag-editor")
        self.client, self.on_change, self.on_search = client, on_change, on_search
        self.tags = list(tags)
        self.info = {}  # tag -> (state, info, suggestions)
        self.dismissed = set()
        self.editing = None
        self.rows, self.selected, self.prefix = [], -1, ""
        self._timer = self._request = 0
        self._previous = self._note = ""

        self.chips = _wrap_box()
        self.corrections = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.entry = Gtk.Entry(hexpand=True, placeholder_text="Add tags, separated by commas")
        line = Gtk.Box(spacing=6)
        line.append(self.entry)
        if action:
            search = Gtk.Button(label=action)
            search.add_css_class("suggested-action")
            search.connect("clicked", lambda _: self.search())
            line.append(search)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("boxed-list")
        self.listbox.connect("row-activated", lambda _, row: self.accept(row.get_index()))
        self.scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, max_content_height=190,
            propagate_natural_height=True, child=self.listbox, visible=False)
        self.status = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.status.add_css_class("caption")
        for widget in (self.chips, self.corrections, line, self.scroller, self.status):
            self.append(widget)

        self.entry.connect("changed", self._on_text)
        self.entry.connect("activate", lambda _: self._on_enter())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)
        self.render()
        threading.Thread(target=self._warm, daemon=True).start()

    def _warm(self):
        try:
            self.client.warm()
        except ApiError:
            pass  # suggestions still try the network when you type

    # Tag list actions
    def add(self, new):
        at, self.editing = self.editing, None
        self.tags, added, rejected, duplicates = taglib.merge(self.tags, new, at)
        notes = []
        if rejected:
            notes.append("That tag is blocked, so it was not added.")
        if duplicates:
            notes.append("Already added: " + ", ".join(duplicates))
        self._note = " ".join(notes)
        self._changed()

    def remove(self, index):
        self.cancel_edit()
        del self.tags[index]
        self._changed()

    def move(self, source, target):
        if source == target or not 0 <= target < len(self.tags) or not 0 <= source < len(self.tags):
            return
        self.cancel_edit()
        self.tags.insert(target, self.tags.pop(source))
        self._changed()
        list(_children(self.chips))[target].get_first_child().grab_focus()

    def edit(self, index):
        self.editing = index
        self.entry.set_text(self.tags[index])
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self.render()

    def cancel_edit(self):
        if self.editing is not None:
            self.editing = None
            self.entry.set_text("")
            self.render()

    def apply(self, tag, new):
        index = self.tags.index(tag)
        self.cancel_edit()
        self.tags, added, _, _ = taglib.merge(self.tags, new, index)
        if not added:  # the correction already exists, so only drop the original
            self.tags.remove(tag)
        self._changed()

    def keep(self, tag):
        self.dismissed.add(tag)
        self.render()

    def commit(self):
        """Turn text still in the entry into tags."""
        text = self.entry.get_text()
        if text.strip():
            self.entry.set_text("")
            self.add(taglib.parse(text))

    def search(self):
        self.commit()
        self.on_search()

    def _changed(self):
        self.on_change(taglib.serialize(self.tags))
        self.render()
        self.verify()

    # Verification runs on a worker thread
    def verify(self):
        pending = [t for t in self.tags if self.info.get(t, ("offline",))[0] == "offline"]
        if not pending:
            return
        for tag in pending:
            self.info[tag] = ("checking", None, [])
        self.render()
        threading.Thread(target=self._verify_thread, args=(pending,), daemon=True).start()

    def _verify_thread(self, pending):
        for tag in pending:
            try:
                result, error = self.client.check(tag), ""
            except ApiError as problem:
                result, error = ("offline", None, []), str(problem)
            GLib.idle_add(self._verified, tag, result, error)

    def _verified(self, tag, result, error):
        self.info[tag] = result
        if error:
            self._note = error + " Your tags are kept as typed."
        self.render()
        return False

    # Drawing
    def render(self):
        _clear(self.chips)
        _clear(self.corrections)
        unverified = False
        for index, tag in enumerate(self.tags):
            state, info, suggestions = self.info.get(tag, ("checking", None, []))
            unverified |= state in ("unknown", "offline")
            self.chips.append(self._chip(index, tag, state, info))
            if state == "unknown" and suggestions and tag not in self.dismissed:
                self.corrections.append(self._correction(tag, suggestions))
        self.chips.set_visible(bool(self.tags))
        note = self._note or ("Tags marked ? are unverified." if unverified else "")
        self.status.set_label(note)
        self.status.set_visible(bool(note))

    def _chip(self, index, tag, state, info):
        chip = Gtk.Box()
        chip.add_css_class("tag-chip")
        if index == self.editing:
            chip.add_css_class("editing")
        mark = " ?" if state in ("unknown", "offline") else ""
        name = Gtk.Button(label=tag + mark)
        if info:
            category = info.get("category", 0)
            name.add_css_class(f"tag-cat-{category}")
            detail = f"{taglib.CATEGORIES.get(category, 'Tag')}, {short_count(info.get('count', 0))} posts"
        else:
            detail = {"checking": "Checking", "skipped": "Search option"}.get(state, "Unverified")
        name.set_tooltip_text(f"{detail}. Click to edit. Ctrl+arrows to reorder.")
        name.connect("clicked", lambda _: self.edit(index))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_chip_key, index)
        name.add_controller(keys)
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text=f"Remove {tag}")
        close.connect("clicked", lambda _: self.remove(index))
        chip.append(name)
        chip.append(close)
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE,
                              propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(str(index)))
        drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        drop.connect("drop", lambda _t, value, _x, _y:
                     value.isdigit() and (self.move(int(value), index) or True))
        chip.add_controller(drag)
        chip.add_controller(drop)
        return chip

    def _correction(self, tag, suggestions):
        row = _wrap_box()
        row.add_css_class("tag-correction")
        row.append(Gtk.Label(label=f"“{tag}” is not a Danbooru tag. Did you mean:"))
        for suggestion in suggestions:
            text = ", ".join(suggestion["tags"])
            label = text if len(suggestions) > 1 else f"Apply {text}"
            button = Gtk.Button(label=label, tooltip_text=f"Apply correction: {text}")
            button.connect("clicked", lambda _, new=suggestion["tags"]: self.apply(tag, new))
            row.append(button)
        keep = Gtk.Button(label="Keep original")
        keep.add_css_class("flat")
        keep.connect("clicked", lambda _: self.keep(tag))
        row.append(keep)
        return row

    # Input and autocomplete
    def _on_text(self, entry):
        text = entry.get_text()
        previous, self._previous = self._previous, text
        if "," in text or "\n" in text:
            pasted = len(text) - len(previous) > 1
            head, tail = (text, "") if pasted else text.rsplit(",", 1)
            entry.set_text(tail.lstrip())
            self.add(taglib.parse(head))
            return
        self._request += 1  # anything already in flight is now outdated
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        prefix, name = taglib._split_prefix(taglib.normalize(text))
        if len(name) < 2 or taglib.is_metatag(name):
            self.hide_suggestions()
            return
        self.show_suggestions(self._request, prefix, self.client.instant(name), "")  # no waiting
        self._timer = GLib.timeout_add(DEBOUNCE_MS, self._fetch, name, prefix, self._request)

    def _fetch(self, name, prefix, request):
        self._timer = 0
        threading.Thread(target=self._fetch_thread, args=(name, prefix, request), daemon=True).start()
        return False

    def _fetch_thread(self, name, prefix, request):
        try:
            rows, error = self.client.autocomplete(name), ""
        except ApiError as problem:
            rows, error = [], str(problem)
        GLib.idle_add(self.show_suggestions, request, prefix, rows, error)

    def show_suggestions(self, request, prefix, rows, error):
        if request != self._request:
            return False
        if self.rows and (error or self.selected >= 0):  # keep what is shown or being chosen
            if error:
                self._note = error + " Showing saved suggestions."
                self.render()
            return False
        self.hide_suggestions()
        self.rows, self.prefix = rows, prefix
        for row in rows:
            line = Gtk.Box(spacing=8, margin_start=8, margin_end=8, margin_top=4, margin_bottom=4)
            text = row["name"] + (f"  (from {row['alias']})" if row.get("alias") else "")
            line.append(Gtk.Label(label=text, xalign=0, hexpand=True, ellipsize=3))
            category = Gtk.Label(label=taglib.CATEGORIES.get(row["category"], "Tag"))
            category.add_css_class(f"tag-cat-{row['category']}")
            count = Gtk.Label(label=short_count(row["count"]), width_chars=6, xalign=1)
            count.add_css_class("dim-label")
            line.append(category)
            line.append(count)
            self.listbox.append(Gtk.ListBoxRow(child=line, can_focus=False))
        self.scroller.set_visible(bool(rows))
        if error:
            self._note = error + " Your tags are kept as typed."
            self.render()
        return False

    def hide_suggestions(self):
        self.rows, self.selected = [], -1
        _clear_rows(self.listbox)
        self.scroller.set_visible(False)

    def accept(self, index):
        row = self.rows[index]
        tag = self.prefix + row["name"]
        self.info[tag] = ("valid", row, [])
        self.entry.set_text("")
        self.add([tag])
        self.entry.grab_focus()

    def _on_enter(self):
        text = self.entry.get_text()
        if 0 <= self.selected < len(self.rows):
            self.accept(self.selected)
        elif text.strip():
            self.entry.set_text("")
            self.add(taglib.parse(text))
        elif self.editing is not None:
            self.cancel_edit()
        else:
            self.on_search()

    def _on_key(self, _controller, key, _code, state):
        count = len(self.rows)
        if count and key in (Gdk.KEY_Down, Gdk.KEY_Up):
            if key == Gdk.KEY_Down:
                self.selected = (self.selected + 1) % count
            else:
                self.selected = (self.selected if self.selected > 0 else count) - 1
            self.listbox.select_row(self.listbox.get_row_at_index(self.selected))
        elif count and key == Gdk.KEY_Tab and not state & Gdk.ModifierType.SHIFT_MASK:
            self.accept(max(self.selected, 0))
        elif key == Gdk.KEY_Escape and count:
            self._request += 1
            self.hide_suggestions()
        elif key == Gdk.KEY_Escape and self.editing is not None:
            self.cancel_edit()
        else:
            return False
        return True

    def _on_chip_key(self, _controller, key, _code, state, index):
        if state & Gdk.ModifierType.CONTROL_MASK and key in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.move(index, index + (1 if key == Gdk.KEY_Right else -1))
        elif key == Gdk.KEY_Delete:
            self.remove(index)
        else:
            return False
        return True


def _clear_rows(listbox):
    row = listbox.get_row_at_index(0)
    while row:
        listbox.remove(row)
        row = listbox.get_row_at_index(0)
