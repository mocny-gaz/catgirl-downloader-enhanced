# window.py
#
# Copyright 2026 SilverOS
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import threading
import requests
from gi.repository import Gtk, Adw, Gdk, GdkPixbuf, GLib, Gio, GObject

from .catgirl import CatgirlDownloaderAPI
from .waifu import WaifuDownloaderAPI
from .danbooru import DanbooruDownloaderAPI
from .kitsune import KitsuneDownloaderAPI
from .preferences import UserPreferences
from .bookmarks import Bookmarks
from .gelbooru import GelbooruDownloaderAPI
from . import extras
from .presets import BOORUS, Presets
from .presetwindow import open_preset_editor
from .custom import CustomDownloaderAPI
from .imageview import SharpPaintable
from .tageditor import TagEditor
from . import tags as taglib


def load_image_with_callback(url, callback, error_callback=None, headers=None):
    """
    Load an image from URL and call the callback with the pixbuf loader when complete.
    
    Args:
        url (str): The URL of the image to load
        callback (callable): Function to call when image is loaded successfully.
                           Should accept (pixbuf_loader, content_bytes) as argument
        error_callback (callable, optional): Function to call on error.
                                           Should accept (exception) as argument
    """ 
    def _load_image():
        pixbuf_loader = GdkPixbuf.PixbufLoader()
        data = bytearray()
        try:
            response = requests.get(url, headers=headers, stream=True, timeout=30)
            response.raise_for_status()
            
            for chunk in response.iter_content(chunk_size=1024):
                data.extend(chunk)
                pixbuf_loader.write(chunk)
            
            pixbuf_loader.close()
            
            # Schedule callback on main thread
            GLib.idle_add(callback, pixbuf_loader, bytes(data))
            
        except Exception as e:
            print(f"Exception loading image: {e}")
            if error_callback:
                GLib.idle_add(error_callback, e)
    
    # Run the loading in a separate thread to avoid blocking the UI
    thread = threading.Thread(target=_load_image)
    thread.daemon = True
    thread.start()

class SourceItem(GObject.Object):
    __gtype_name__ = 'SourceItem'

    def __init__(self, id, name, description, api, icon=None, kind=""):
        super().__init__()
        self.id = id
        self.name = name
        self.description = description
        self.api = api
        self.icon = icon
        self.kind = kind

SOURCE_TYPES = {
    "catgirl": CatgirlDownloaderAPI, "waifu": WaifuDownloaderAPI, "kitsune": KitsuneDownloaderAPI,
    "danbooru": DanbooruDownloaderAPI, "gelbooru": GelbooruDownloaderAPI, "url": CustomDownloaderAPI,
}


@Gtk.Template(resource_path='/moe/nyarchlinux/catgirldownloader/../data/ui/window.ui')
class CatgirldownloaderWindow(Adw.ApplicationWindow):
    __gtype_name__ = 'CatgirldownloaderWindow'

    refresh_button = Gtk.Template.Child("refresh_button")
    spinner = Gtk.Template.Child("spinner")
    image = Gtk.Template.Child("image")
    save_button = Gtk.Template.Child("savebutton")
    auto_reload_switch = Gtk.Template.Child("auto_reload_switch")
    source_selector = Gtk.Template.Child("source_selector")
    toast_overlay = Gtk.Template.Child("toast_overlay")
    bookmark_button = Gtk.Template.Child("bookmark_button")
    menu_button = Gtk.Template.Child("menu_button")
    tags_button = Gtk.Template.Child("tags_button")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.settings = UserPreferences()

        self.presets = Presets(self.settings)
        self.downloaders = {}
        self.source_store = Gio.ListStore(item_type=SourceItem)
        self.selected_id = None
        self._rebuilding = False
        self.texture = None
        self.tags_popover = None
        self.tags_button.connect("clicked", self.on_tags_clicked)

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self.setup_source_item)
        factory.connect("bind", self.bind_source_item)
        self.source_selector.set_factory(factory)
        
        # Configure list factory for the dropdown list to use the complex layout
        self.source_selector.set_list_factory(factory)
        
        # Configure a simple factory for the selected item display (button content)
        # We just want the name of the source here
        button_factory = Gtk.SignalListItemFactory()
        button_factory.connect("setup", self.setup_source_button_item)
        button_factory.connect("bind", self.bind_source_button_item)
        self.source_selector.set_factory(button_factory)
        
        self.source_selector.set_model(self.source_store)
        self.reload_sources(self.settings.get_preference("source"))
        self.source_selector.connect("notify::selected-item", self.on_source_changed)

        self.info = None
        self.imagecontent = None
        self.image_extension = None

        self._is_loading = False
        self._auto_reload_timeout_id = None
        self._auto_reload_interval = self._get_auto_reload_interval()

        enabled = self._get_auto_reload_enabled()
        self.auto_reload_switch.set_active(enabled)
        self.auto_reload_switch.connect("notify::active", self.on_auto_reload_toggle)

        self.current = None  # source, url and info of the displayed image
        self.bookmarks = Bookmarks(self.settings.directory)
        self.bookmark_button.connect("clicked", self.on_bookmark_clicked)
        self.stats_menu = Gio.Menu()
        self.menu_button.get_menu_model().prepend_section(None, self.stats_menu)
        self.stats = extras.Stats(self.settings.directory)
        self.history = extras.History(self.settings.directory)
        self._update_stats()
        self.apply_image_size()

        self.refresh_button.connect("clicked", self.async_reloadimage)
        self.save_button.connect("clicked", self.on_save_clicked)
        self.async_reloadimage()

    def setup_source_button_item(self, factory, list_item):
        label = Gtk.Label(halign=Gtk.Align.START)
        list_item.set_child(label)

    def bind_source_button_item(self, factory, list_item):
        label = list_item.get_child()
        item = list_item.get_item()
        if item:
            label.set_label(item.name)

    def setup_source_item(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_size_request(300, -1)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        avatar = Adw.Avatar(size=32)
        avatar.set_show_initials(True)
        avatar.set_visible(False)
        box.append(avatar)

        image = Gtk.Image(icon_size=Gtk.IconSize.LARGE)
        image.set_size_request(32, 32)
        image.set_visible(False)
        box.append(image)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        vbox.set_valign(Gtk.Align.CENTER)
        vbox.set_hexpand(True)
        
        title_label = Gtk.Label(halign=Gtk.Align.START)
        title_label.add_css_class("heading")
        vbox.append(title_label)
        
        desc_label = Gtk.Label(halign=Gtk.Align.START)
        desc_label.add_css_class("caption")
        desc_label.set_wrap(True)
        desc_label.set_max_width_chars(48)
        vbox.append(desc_label)
        
        box.append(vbox)

        settings_btn = Gtk.Button(label="✎", tooltip_text="Edit")
        settings_btn.add_css_class("circular")
        settings_btn.set_valign(Gtk.Align.CENTER)
        box.append(settings_btn)

        list_item.set_child(box)

    def bind_source_item(self, factory, list_item):
        box = list_item.get_child()
        item = list_item.get_item()
        
        avatar = box.get_first_child()
        image = avatar.get_next_sibling()
        
        if item.icon:
            avatar.set_visible(False)
            image.set_visible(True)
            image.set_from_icon_name(item.icon)
        else:
            image.set_visible(False)
            avatar.set_visible(True)
            avatar.set_text(item.name)
        
        vbox = image.get_next_sibling()
        title_label = vbox.get_first_child()
        title_label.set_label(item.name)
        
        desc_label = title_label.get_next_sibling()
        desc_label.set_label(item.description)
        
        settings_btn = vbox.get_next_sibling()
        
        if hasattr(settings_btn, "_handler_id"):
             settings_btn.disconnect(settings_btn._handler_id)
        
        def on_settings_clicked(btn):
            btn.get_ancestor(Gtk.Popover).popdown()
            self.edit_source(item.id)
            
        settings_btn._handler_id = settings_btn.connect("clicked", on_settings_clicked)
        settings_btn.set_visible(item.id != "+add")
        desc_label.set_visible(bool(item.description))

    def reload_sources(self, selected):
        self._rebuilding = True
        self.downloaders = {}
        self.source_store.remove_all()
        self.source_store.append(
            SourceItem("+add", "Add custom source", "", None, "list-add-symbolic"))
        index = 1  # position 0 is the add entry
        for preset in self.presets.all():
            api = SOURCE_TYPES[preset["type"]](settings=self.settings)
            api.tags = preset["value"]
            self.downloaders[preset["id"]] = api
            if preset["id"] == selected:
                index = self.source_store.get_n_items()
            self.source_store.append(SourceItem(
                preset["id"], preset["name"], preset["description"], api, preset["icon"], preset["type"]))
        self.source_selector.set_selected(index)
        self.selected_id = self.source_store.get_item(index).id
        self.tag_client = self.downloaders["danbooru"].client
        self._rebuilding = False

    def on_source_changed(self, dropdown, _pspec):
        item = dropdown.get_selected_item()
        if self._rebuilding or not item or item.id == self.selected_id:
            return
        if item.id == "+add":
            def add():
                self.reload_sources(self.selected_id)
                self.edit_source(None)
            GLib.idle_add(lambda: add() and False)
            return
        self.selected_id = item.id
        self.settings.set_preference("source", item.id)
        self.async_reloadimage()

    def edit_source(self, key):
        return open_preset_editor(self, key)

    def save_preset(self, key, name, kind, value):
        self._select(self.presets.save(key, name, kind, value))

    def delete_preset(self, key):
        self.presets.delete(key)
        self._select(key if self.presets.get(key) else "catgirl")

    def _select(self, key):
        self.reload_sources(key)
        self.settings.set_preference("source", key)
        self.async_reloadimage()

    def _update_stats(self):
        split = Gio.Menu()
        split.append(f"SFW: {self.stats.sfw}", None)
        split.append(f"NSFW: {self.stats.nsfw}", None)
        self.stats_menu.remove_all()
        self.stats_menu.append_submenu(f"Images seen: {self.stats.sfw + self.stats.nsfw}", split)

    def _scale(self):
        native = self.get_native()
        surface = native.get_surface() if native else None
        if surface and hasattr(surface, "get_scale"):
            return surface.get_scale()
        return self.get_scale_factor()

    def apply_image_size(self):
        """Always fit the window. Small images grow only if the user wants that."""
        enlarge = bool(self.settings.get_preference("enlarge_small"))
        self.image.set_content_fit(Gtk.ContentFit.CONTAIN if enlarge else Gtk.ContentFit.SCALE_DOWN)
        if self.texture:
            self.image.set_paintable(SharpPaintable(self.texture, self._scale()))

    def on_tags_clicked(self, button):
        preset = self.presets.get(self.selected_id)
        if preset["type"] not in BOORUS:
            self.edit_source(preset["id"])
            return
        if self.tags_popover:
            self.tags_popover.unparent()
        popover = self.tags_popover = Gtk.Popover()

        def changed(value):
            self.presets.save(preset["id"], preset["name"], preset["type"], value)
            self.downloaders[preset["id"]].tags = value

        def search():
            popover.popdown()
            self.async_reloadimage()

        editor = TagEditor(self.tag_client, taglib.load(preset["value"]), changed, search)
        editor.set_size_request(440, -1)
        popover.set_child(editor)
        popover.set_parent(button)
        popover.popup()
        editor.entry.grab_focus()
        editor.verify()

    def _start_loading(self):
        self._is_loading = True
        self._cancel_auto_reload()
        self.spinner.set_visible(True)
        self.spinner.start()

    def show_bookmark(self, entry):
        if self._is_loading:
            return
        self._start_loading()
        api = self.downloaders.get(entry["source"]) or self.downloaders.get(entry.get("type")) \
            or self.downloaders["catgirl"]
        load_image_with_callback(
            entry["url"],
            lambda loader, data: self._on_image_loaded(
                loader, data, entry.get("info"), entry["source"], entry["url"], fetched=False),
            self._on_image_error,
            api.get_request_headers(),
        )

    def on_bookmark_clicked(self, button=None):
        if not self.current:
            return
        api, info = self.downloaders.get(self.current["source"]), self.current["info"]
        link = (api.get_link(info) if api else None) or self.current["url"]
        artist = api.get_artist(info) if api else None
        try:
            added = self.bookmarks.toggle(dict(self.current, link=link, artist=artist))
        except OSError:
            self._toast("Could not save the bookmark")
            return
        self.update_bookmark_button()
        self._toast("Bookmarked" if added else "Bookmark removed")

    def update_bookmark_button(self):
        saved = bool(self.current) and self.bookmarks.has(self.current["url"])
        self.bookmark_button.set_label("★" if saved else "☆")
        self.bookmark_button.set_tooltip_text("Remove bookmark" if saved else "Bookmark")

    def _get_auto_reload_enabled(self) -> bool:
        enabled = self.settings.get_preference("auto_reload_enabled")
        if isinstance(enabled, bool):
            return enabled
        if isinstance(enabled, str):
            return enabled.lower() in ("1", "true", "yes", "on")
        return False

    def _get_auto_reload_interval(self) -> int:
        seconds = self.settings.get_preference("auto_reload_interval")
        try:
            seconds = int(seconds) if seconds is not None else 30
        except Exception:
            seconds = 30
        if seconds < 1:
            seconds = 1
        return seconds

    def set_auto_reload_interval(self, seconds: int):
        try:
            seconds = int(seconds)
        except Exception:
            seconds = 30
        if seconds < 1:
            seconds = 1
        self._auto_reload_interval = seconds
        self.settings.set_preference("auto_reload_interval", seconds)
        if self.auto_reload_switch.get_active() and not self._is_loading:
            self._schedule_next_auto_reload()

    def on_auto_reload_toggle(self, switch, _):
        active = bool(switch.get_active())
        self.settings.set_preference("auto_reload_enabled", active)
        if not active:
            self._cancel_auto_reload()
            return
        if not self._is_loading:
            self._schedule_next_auto_reload()

    def _cancel_auto_reload(self):
        if self._auto_reload_timeout_id is not None:
            GLib.source_remove(self._auto_reload_timeout_id)
            self._auto_reload_timeout_id = None

    def _schedule_next_auto_reload(self):
        if not self.auto_reload_switch.get_active():
            return
        self._cancel_auto_reload()

        seconds = int(self._auto_reload_interval) if self._auto_reload_interval else 30
        if seconds < 1:
            seconds = 1

        self._auto_reload_timeout_id = GLib.timeout_add_seconds(
            seconds,
            self._on_auto_reload_timeout,
        )

    def _on_auto_reload_timeout(self):
        self._auto_reload_timeout_id = None
        if not self.auto_reload_switch.get_active():
            return False
        self.async_reloadimage()
        return False

    def async_reloadimage(self, az=None):
        """Call the function to load the image on another thread
        """
        if self._is_loading:
            return
        self._start_loading()

        source_id = None
        item = self.source_selector.get_selected_item()
        if item:
            source_id = item.id

        if not source_id:
            # Fallback if no selection
            if self.source_store.get_n_items() > 0:
                source_id = self.source_store.get_item(0).id
        
        # Should not happen if store populated, but handle safely
        if not source_id and self.downloaders:
             source_id = next(iter(self.downloaders))

        t = threading.Thread(target=self._fetch_url_thread, args=[source_id], daemon=True)
        t.start()

    def _fetch_url_thread(self, source_id=None):
        try:
            if not source_id:
                source_id = next(iter(self.downloaders))

            ct = self.downloaders.get(source_id)
            if not ct:
                ct = self.downloaders[next(iter(self.downloaders))]
                
            nsfw_mode_setting = self.settings.get_preference("nsfw_mode")
            anti_repeat = bool(self.settings.get_preference("anti_repeat"))
            ct.skip = self.history.seen if anti_repeat else (lambda url: False)
            for _ in range(5 if anti_repeat else 1):
                url = ct.get_image_url(nsfw_mode_setting) if nsfw_mode_setting is not None else ct.get_image_url()
                if not url or not ct.skip(url):
                    break
            if url and ct.skip(url):
                GLib.idle_add(self._toast, "No new image found, showing a repeat")
            info = getattr(ct, "info", None)
            
            if url:
                load_image_with_callback(
                    url, 
                    lambda loader, data: self._on_image_loaded(loader, data, info, source_id, url), 
                    self._on_image_error,
                    ct.get_request_headers(),
                )
            else:
                 message = getattr(ct, "error", None) or "Could not retrieve image URL"
                 GLib.idle_add(self._on_image_error, Exception(message), message)
        except Exception as e:
            print(f"Error fetching URL: {e}")
            GLib.idle_add(self._on_image_error, e)

    def _on_image_loaded(self, loader, content, info, source_id, url, fetched=True):
        try:
            preset = self.presets.get(source_id)
            kind = preset["type"] if preset else source_id
            if fetched:
                self.stats.add(extras.is_nsfw(kind, info))
                self.history.add(url)
                self._update_stats()
            self.current = {"source": source_id, "type": kind, "url": url, "info": info}
            self.update_bookmark_button()
            self.info = info
            self.imagecontent = content
            
            # Loader is already closed and should have pixbuf
            pixbuf = loader.get_pixbuf()
            self.texture = Gdk.Texture.new_for_pixbuf(pixbuf)
            self.apply_image_size()
            self.image.set_tooltip_text(
                f"{pixbuf.get_width()} × {pixbuf.get_height()} px, {len(content) // 1024} KB")
            
            image_format = loader.get_format()
            if image_format and image_format.extensions:
                self.image_extension = image_format.extensions[0]
                
            self.image.set_visible(True)
        except Exception as e:
            print(f"Error displaying image: {e}")
        finally:
            self._finish_loading()
            
    def _on_image_error(self, error, message="Could not load the image"):
        print(f"Image loading error: {error}")
        toast = Adw.Toast.new(GLib.markup_escape_text(message))
        self.toast_overlay.add_toast(toast)
        self._finish_loading()

    def _finish_loading(self):
        self.spinner.stop()
        self.spinner.set_visible(False)
        self._is_loading = False
        if self.auto_reload_switch.get_active():
            self._schedule_next_auto_reload()

    def _toast(self, message):
        self.toast_overlay.add_toast(Adw.Toast.new(GLib.markup_escape_text(message)))

    def on_save_clicked(self, button):
        """Save directly to the default folder when auto-save is on, ask otherwise."""
        if not self.imagecontent:
            return
        if self.settings.get_auto_save_enabled():
            self.save_to_download_path()
        else:
            self.file_chooser_dialog()

    def get_selected_downloader(self):
        if self.current:  # the source that produced the displayed image
            return self.downloaders.get(self.current["source"])
        item = self.source_selector.get_selected_item()
        if item:
            return self.downloaders.get(item.id)
        if self.downloaders:
            return self.downloaders[next(iter(self.downloaders))]
        return None

    @staticmethod
    def unique_path(path):
        """Return a path that does not overwrite an existing file."""
        if not os.path.exists(path):
            return path
        folder, name = os.path.split(path)
        stem, ext = os.path.splitext(name)
        counter = 1
        while True:
            candidate = os.path.join(folder, f"{stem}-{counter}{ext}")
            if not os.path.exists(candidate):
                return candidate
            counter += 1

    def save_to_download_path(self):
        folder = self.settings.get_download_path()
        filename = extras.file_name(
            self.current["url"], self.settings.get_preference("file_name_mode"),
            self.settings.get_preference("file_name_custom") or "catgirl", self.image_extension)
        try:
            os.makedirs(folder, exist_ok=True)
            path = self.unique_path(os.path.join(folder, filename))
            with open(path, "wb") as f:
                f.write(self.imagecontent)
            self.toast_overlay.add_toast(Adw.Toast.new(GLib.markup_escape_text(f"Saved to {os.path.basename(path)}")))
        except Exception as e:
            print(f"Error saving image: {e}")
            self.toast_overlay.add_toast(Adw.Toast.new("Could not save image"))

    def file_chooser_dialog(self, ae=None):
        """Ask where to save the image."""
        if not self.imagecontent:
            return
        content = self.imagecontent
        name = extras.file_name(
            self.current["url"], self.settings.get_preference("file_name_mode"),
            self.settings.get_preference("file_name_custom") or "catgirl", self.image_extension)
        dialog = Gtk.FileDialog(title="Save file", modal=True, initial_name=name)
        folder = self.settings.get_download_path()
        if os.path.isdir(folder):
            dialog.set_initial_folder(Gio.File.new_for_path(folder))

        def done(source, result):
            try:
                path = source.save_finish(result).get_path()
            except GLib.Error:
                return  # cancelled
            try:
                with open(path, "wb") as file:
                    file.write(content)
            except (OSError, TypeError):
                self._toast("Could not save image")

        dialog.save(self, None, done)
