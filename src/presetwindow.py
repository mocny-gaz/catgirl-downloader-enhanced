from gi.repository import Adw, Gtk

from . import tags as taglib
from .presets import BOORUS, TYPES
from .suggest import SuggestEntry, provider
from .tageditor import TagEditor


def open_preset_editor(window, key=None):
    new = key is None
    preset = {"type": "danbooru", "name": "", "value": "", "custom": True} if new else window.presets.get(key)
    dialog = Adw.Window(title="Add source" if new else "Edit source", transient_for=window,
                        modal=True, default_width=560, default_height=520)
    kinds = list(TYPES)
    name = Adw.EntryRow(title="Name", text=preset["name"])
    kind = Adw.ComboRow(title="Source", model=Gtk.StringList.new([TYPES[k][0] for k in kinds]),
                        selected=kinds.index(preset["type"]), sensitive=preset["custom"])
    group = Adw.PreferencesGroup()
    group.add(name)
    group.add(kind)
    hint = Gtk.Label(xalign=0, wrap=True)
    hint.add_css_class("dim-label")
    text = SuggestEntry(lambda: provider(window, kinds[kind.get_selected()]),
                        "" if preset["type"] in BOORUS else preset["value"])
    state = {"save": not new}

    def booru():
        return kinds[kind.get_selected()] in BOORUS

    def finish():
        state["save"] = True
        dialog.close()

    editor = TagEditor(window.tag_client, taglib.load(preset["value"]) if preset["type"] in BOORUS else [],
                       lambda _: None, finish, action=None)

    def update(*_):
        editor.set_visible(booru())
        text.set_visible(not booru())
        text.hide_suggestions()
        hint.set_label(TYPES[kinds[kind.get_selected()]][2])

    def value():
        if booru():
            editor.commit()
            return taglib.serialize(editor.tags)
        raw = text.get_text().strip()
        if kinds[kind.get_selected()] == "url":
            return raw
        return ", ".join(t.strip() for t in raw.split(",")
                         if t.strip() and not taglib.is_blocked(taglib.normalize(t)))

    def closing(*_):
        if state["save"]:
            result = (name.get_text().strip(), kinds[kind.get_selected()], value())
            if new or result != (preset["name"], preset["type"], preset["value"]):
                window.save_preset(key, *result)
        return False

    buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
    if not new:
        remove = Gtk.Button(label="Delete" if preset["custom"] else "Reset to default")
        remove.add_css_class("destructive-action")

        def delete(_):
            state["save"] = False
            dialog.close()
            window.delete_preset(key)

        remove.connect("clicked", delete)
        buttons.append(remove)
    save = Gtk.Button(label="Add" if new else "Save")
    save.add_css_class("suggested-action")
    save.connect("clicked", lambda _: finish())
    buttons.append(save)

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                   margin_top=12, margin_bottom=16, margin_start=16, margin_end=16)
    for widget in (group, hint, editor, text, buttons):
        body.append(widget)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box.append(Gtk.HeaderBar())
    box.append(Gtk.ScrolledWindow(child=body, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
    dialog.set_content(box)
    kind.connect("notify::selected", update)
    text.entry.connect("activate", lambda _: finish())
    dialog.connect("close-request", closing)
    update()
    editor.verify()
    dialog.suggest = text
    dialog.editor, dialog.name_row, dialog.text_entry, dialog.save_button = editor, name, text.entry, save
    dialog.present()
    return dialog
