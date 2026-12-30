from gi.repository import Adw, Gtk


def open_link(parent, link):
    if not link.startswith(("https://", "http://")):
        return
    if hasattr(Gtk, "UriLauncher"):
        Gtk.UriLauncher.new(link).launch(parent, None, None)
    else:
        Gtk.show_uri(parent, link, 0)


def open_bookmarks(window):
    dialog = Adw.PreferencesWindow(title="Bookmarks", transient_for=window, modal=True,
                                   default_width=560, default_height=460)
    page = Adw.PreferencesPage()
    group = Adw.PreferencesGroup()
    page.add(group)
    dialog.add(page)
    entries = window.bookmarks.all()
    if not entries:
        group.set_description("No bookmarks yet. Press the star button to add one.")

    def button(row, icon, tooltip, action):
        widget = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER)
        widget.add_css_class("flat")
        widget.connect("clicked", lambda _: action())
        row.add_suffix(widget)

    def add_row(entry):
        preset = window.presets.get(entry["source"])
        source = preset["name"] if preset else "Removed source"
        link = entry.get("link") or entry["url"]
        row = Adw.ActionRow(use_markup=False, subtitle_lines=1)
        row.set_title(f"{source}: {entry['artist']}" if entry.get("artist") else source)
        row.set_subtitle(f"{entry.get('added', '')}  {link}")
        row.set_activatable(True)
        rows.append(row)

        def show():
            dialog.close()
            window.show_bookmark(entry)

        def remove():
            window.bookmarks.remove(entry["url"])
            group.remove(row)
            window.update_bookmark_button()

        row.connect("activated", lambda _: show())  # Enter or a click
        button(row, "view-reveal-symbolic", "Show in app", show)
        button(row, "insert-link-symbolic", "Open in browser", lambda: open_link(dialog, link))
        button(row, "user-trash-symbolic", "Remove bookmark", remove)
        group.add(row)

    rows = []
    for entry in reversed(entries):
        add_row(entry)
    if rows:
        group.set_description("Up and Down choose, Enter opens. Then Left and Right browse.")
    dialog.present()
    if rows:
        rows[0].grab_focus()
    return dialog
