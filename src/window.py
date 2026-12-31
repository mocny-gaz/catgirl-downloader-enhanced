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
from collections import OrderedDict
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
from .imageview import SharpPaintable, fingerprint, upscale_image
from .preload import Preloader
from . import upscale
from .tageditor import TagEditor, load_css
from .net import session
from . import tags as taglib


class LoadError(Exception):
    """A reason that can be shown to the user."""


def decode(data):
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    pixbuf = loader.get_pixbuf()
    extensions = loader.get_format().get_extensions()
    return pixbuf.apply_embedded_orientation() or pixbuf, extensions[0] if extensions else None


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
    back_button = Gtk.Template.Child("back_button")
    forward_button = Gtk.Template.Child("forward_button")
    image = Gtk.Template.Child("image")
    save_button = Gtk.Template.Child("savebutton")
    auto_reload_switch = Gtk.Template.Child("auto_reload_switch")
    source_selector = Gtk.Template.Child("source_selector")
    toast_overlay = Gtk.Template.Child("toast_overlay")
    bookmark_button = Gtk.Template.Child("bookmark_button")
    upscale_button = Gtk.Template.Child("upscale_button")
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
        self.pixbuf = None
        self.views, self.position = [], -1  # recently shown images
        self.shot, self._marks_ready = None, {}  # image on screen, next bookmark
        self._api_lock, self._upscale_lock = threading.Lock(), threading.Lock()
        self.preloader = Preloader(self._key, self._preload, self._preload_count, self._strict)
        self.upscale_button.connect("clicked", self.on_upscale_clicked)
        self.browsing, self.marks = None, []  # position while flipping through bookmarks
        self._files = OrderedDict()  # url -> bytes of recent and preloaded bookmark images
        self._hint = None
        self._files_lock = threading.Lock()
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        load_css()
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_resource_path(
            "/moe/nyarchlinux/catgirldownloader/icons")
        self.back_button.connect("clicked", lambda _: self.step(-1))
        self.forward_button.connect("clicked", lambda _: self.step(1))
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
        downloaders = {}
        self.source_store.remove_all()
        self.source_store.append(
            SourceItem("+add", "Add custom source", "", None, "list-add-symbolic"))
        index = 1  # position 0 is the add entry
        for preset in self.presets.all():
            api = SOURCE_TYPES[preset["type"]](settings=self.settings)
            api.tags = preset["value"]
            downloaders[preset["id"]] = api
            if preset["id"] == selected:
                index = self.source_store.get_n_items()
            self.source_store.append(SourceItem(
                preset["id"], preset["name"], preset["description"], api, preset["icon"], preset["type"]))
        self.downloaders = downloaders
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
        self.stats_menu.remove_all()
        if not self.settings.get_preference("show_stats"):
            return
        split = Gio.Menu()
        split.append(f"SFW: {self.stats.sfw}", None)
        split.append(f"NSFW: {self.stats.nsfw}", None)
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
        if self.pixbuf:
            self.image.set_paintable(SharpPaintable(self.pixbuf, self._scale()))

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
        popover.connect("closed", lambda _: self._settings_changed())
        popover.popup()
        editor.entry.grab_focus()
        editor.verify()

    def _start_loading(self):
        self._is_loading = True
        self._cancel_auto_reload()
        self.refresh_button.add_css_class("cg-spin")

    def _finish_loading(self):
        self.refresh_button.remove_css_class("cg-spin")
        self._is_loading = False
        if self.auto_reload_switch.get_active() and self.browsing is None:
            self._schedule_next_auto_reload()

    # Arrow keys and bookmarks
    def _on_key(self, _controller, key, _code, state):
        modifiers = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SHIFT_MASK
        focus = self.get_focus()
        if state & modifiers or isinstance(focus, Gtk.Editable) \
                or (focus and focus.get_ancestor(Gtk.Popover)):
            return False
        if key == Gdk.KEY_Left:
            self.step(-1)
        elif key == Gdk.KEY_Right:
            if self.browsing is None and self.position == len(self.views) - 1:
                self.async_reloadimage()  # past the newest image: get a new one
            else:
                self.step(1)
        elif key == Gdk.KEY_Escape and self.browsing is not None:
            self.leave_bookmarks()
        else:
            return False
        return True

    def show_bookmark(self, entry):
        """Open a bookmark. The arrows then move through all of them."""
        if self._is_loading:
            return
        self.marks = self.bookmarks.all()[::-1]  # same order as the list
        self.browsing = next((i for i, e in enumerate(self.marks) if e["url"] == entry["url"]), None)
        if self.browsing is not None:
            self._load_bookmark(1)

    def leave_bookmarks(self):
        self.browsing = None
        if self.views and not self._is_loading:
            shot = self.views[self.position]
            self._display(shot, decode(shot["data"])[0])
            self._schedule_next_auto_reload()

    def _api_for(self, entry):
        return self.downloaders.get(entry["source"]) or self.downloaders.get(entry.get("type")) \
            or self.downloaders["catgirl"]

    def _file(self, url, api):
        """The original file, from the small memory cache when possible."""
        data = self._files.get(url)
        if data is None:
            response = session.get(url, headers=api.get_request_headers(), timeout=60)
            response.raise_for_status()
            data = response.content
        with self._files_lock:  # two threads can load at once
            self._files[url] = data
            self._files.move_to_end(url)
            while len(self._files) > 8:
                self._files.popitem(last=False)
        return data

    def _bookmark_shot(self, entry, api):
        shot = self._download(entry["source"], entry["url"], entry.get("info"), api)
        shot["type"] = entry.get("type", shot["type"])
        return self._prepare(shot)

    def _load_bookmark(self, direction):
        self._start_loading()
        entry = self.marks[self.browsing]
        following = self.marks[(self.browsing + direction) % len(self.marks)]
        hint = f"Bookmark {self.browsing + 1} of {len(self.marks)}. Arrows browse, Esc leaves."
        if self._hint:
            self._hint.dismiss()
        self._hint = Adw.Toast(title=hint, timeout=2)
        self.toast_overlay.add_toast(self._hint)
        api, next_api = self._api_for(entry), self._api_for(following)

        def work():
            try:
                shot = self._marks_ready.pop(entry["url"], None) or self._bookmark_shot(entry, api)
                if "pixbuf" not in shot:
                    shot["pixbuf"] = decode(shot["data"])[0]
            except Exception as error:
                GLib.idle_add(self._on_image_error, error)
                return
            GLib.idle_add(self._show_bookmarked, shot)
            try:  # ready for the next key press, upscaled too
                if following["url"] != entry["url"]:
                    self._marks_ready = {following["url"]: self._bookmark_shot(following, next_api)}
            except Exception as error:
                print(f"Preload failed: {type(error).__name__}")

        threading.Thread(target=work, daemon=True).start()

    def _show_bookmarked(self, shot):
        try:
            if self.browsing is not None:  # Esc may have been pressed meanwhile
                self._display(shot, shot.pop("pixbuf"))
        finally:
            self._finish_loading()
        return False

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
        self.bookmark_button.set_icon_name("cg-star-filled-symbolic" if saved else "cg-star-symbolic")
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

    # Loading. One worker fetches at a time, so a preloaded image is never raced.
    def async_reloadimage(self, az=None):
        if self._is_loading:
            return
        self.browsing = None
        self._start_loading()
        item = self.source_selector.get_selected_item()
        source_id = item.id if item and item.id in self.downloaders else next(iter(self.downloaders))
        threading.Thread(target=self._load_thread, args=[source_id], daemon=True).start()

    def _key(self, source_id):
        """(what strict preload compares, what always drops a preload)"""
        get = self.settings.get_preference
        return ((source_id, getattr(self.downloaders.get(source_id), "tags", None), bool(get("anti_repeat"))),
                (get("nsfw_mode"), get("auto_upscale"), get("upscale_model")))

    def _preload_count(self):
        count = self.settings.get_preference("preload_count")
        return 1 if count is None else int(count)

    def _strict(self):
        return self.settings.get_preference("strict_preload") is not False

    def _settings_changed(self):
        """Drop preloads that no longer fit and start new ones."""
        if not self._is_loading:
            self.preloader.refill()

    def _avoid(self, queued):
        """What a new load must not repeat: the image on screen and the waiting ones."""
        shown = queued + ([self.shot] if self.shot else [])
        return {"keys": [k for s in shown for k in self.history.keys_of(s["url"], s["info"])],
                "prints": [s["print"] for s in shown if s["print"] is not None]}

    def _preload(self, source_id, queued):
        shot = self._prepare(self._fetch(source_id, self._avoid(queued)))
        del shot["pixbuf"]  # waiting images keep only their file bytes
        return shot

    def _load_thread(self, source_id):
        try:
            shot = self.preloader.take(source_id) \
                or self._prepare(self._fetch(source_id, self._avoid([])))
            if "pixbuf" not in shot:
                shot["pixbuf"] = decode(shot["data"])[0]
        except Exception as error:
            message = str(error) if isinstance(error, LoadError) else "Could not load the image"
            GLib.idle_add(self._on_image_error, error, message)
            return
        GLib.idle_add(self._show_new, shot, source_id)

    # Upscaling
    def _prepare(self, shot):
        """Automatic upscaling, on a worker thread. The original is shown if it fails."""
        preset, pixbuf = self.settings.get_preference("auto_upscale"), shot["pixbuf"]
        if shot["extension"] != "gif" and upscale.binary() \
                and upscale.needed(pixbuf.get_width(), pixbuf.get_height(), preset):
            try:
                self._upscale(shot, preset)
            except Exception as error:
                print(f"Upscaling failed: {error}")
        return shot

    def _upscale(self, shot, preset):
        pixbuf = shot["pixbuf"]
        with self._upscale_lock:  # one at a time, so graphics memory lasts
            data, bigger = upscale_image(pixbuf, preset, self.settings.get_preference("upscale_model"))
        shot["original"] = (shot["data"], shot["extension"], pixbuf.get_width(), pixbuf.get_height())
        shot.update(data=data, extension="png", pixbuf=bigger, upscaled=preset)

    def on_upscale_clicked(self, button=None):
        """Upscale the image on screen to the chosen size. A second click restores it."""
        shot = self.shot
        if not shot or self._is_loading:
            return
        if shot.get("upscaled"):
            restored = dict(shot)
            restored["data"], restored["extension"] = restored.pop("original")[:2]
            del restored["upscaled"]
            self._replace_shot(shot, restored, decode(restored["data"])[0])
            return
        preset = self.settings.get_preference("upscale_target") or "1440p"
        pixbuf = self.pixbuf
        if shot["extension"] == "gif":
            self._toast("Animated images are not upscaled")
        elif not upscale.needed(pixbuf.get_width(), pixbuf.get_height(), preset):
            self._toast(f"This image is already {preset} or larger")
        elif not upscale.binary():
            self._toast("Install the upscaler first, in Settings")
        else:
            self._start_loading()
            copy = dict(shot, pixbuf=pixbuf)

            def done():
                self._finish_loading()
                if self.shot is shot:
                    self._replace_shot(shot, copy, copy.pop("pixbuf"))
                return False

            def work():
                try:
                    self._upscale(copy, preset)
                except Exception as error:
                    message = str(error) if isinstance(error, upscale.UpscaleError) else "Upscaling failed"
                    GLib.idle_add(self._on_image_error, error, message)
                    return
                GLib.idle_add(done)

            threading.Thread(target=work, daemon=True).start()

    def _replace_shot(self, old, new, pixbuf):
        self.views = [new if view is old else view for view in self.views]
        self._display(new, pixbuf)

    def _fetch(self, source_id, avoid):
        api = self.downloaders.get(source_id) or next(iter(self.downloaders.values()))
        nsfw_mode = self.settings.get_preference("nsfw_mode")
        anti_repeat = bool(self.settings.get_preference("anti_repeat"))

        def skip(url, post=None):
            keys = self.history.keys_of(url, post)
            return bool(set(keys) & set(avoid["keys"])) or (anti_repeat and self.history.seen(keys))

        shot, tried = None, set()
        for _ in range(4 if anti_repeat else 1):  # downloads, to catch re-uploaded copies
            for _ in range(6 if anti_repeat else 2):  # cheap tries on address and post data
                with self._api_lock:
                    api.skip = skip
                    url = api.get_image_url(nsfw_mode) if nsfw_mode is not None else api.get_image_url()
                    info = getattr(api, "info", None)
                if not url or not skip(url, info):
                    break
            if not url or url in tried:  # the source has nothing else
                break
            tried.add(url)
            shot = self._download(source_id, url, info, api)
            same = shot["print"] is not None and any(
                bin(shot["print"] ^ other).count("1") <= self.history.NEAR for other in avoid["prints"])
            shot["repeat"] = anti_repeat and (skip(url, info) or same or self.history.similar(shot["print"]))
            if not shot["repeat"]:
                break
        if not shot:
            raise LoadError(getattr(api, "error", None) or "Could not retrieve image URL")
        return shot

    def _download(self, source_id, url, info, api):
        """Get the original file and decode it, on the worker thread."""
        data = self._file(url, api)
        preset = self.presets.get(source_id)
        pixbuf, extension = decode(data)
        return {"source": source_id, "type": preset["type"] if preset else source_id, "url": url,
                "info": info, "data": data, "pixbuf": pixbuf, "extension": extension,
                "print": fingerprint(pixbuf)}

    def _show_new(self, shot, source_id):
        try:
            if self.settings.get_preference("show_stats"):
                self.stats.add(extras.is_nsfw(shot["type"], shot["info"]))
                self._update_stats()
            self.history.add(self.history.keys_of(shot["url"], shot["info"]), shot["print"])
            pixbuf = shot.pop("pixbuf")  # history keeps only the small file bytes
            self.views = (self.views + [shot])[-6:]  # the current image and five before it
            self.position = len(self.views) - 1
            self._display(shot, pixbuf)
            if shot.pop("repeat", False):
                self._toast("No new image found, showing a repeat")
        finally:
            self._finish_loading()
            self.preloader.refill(source_id)
        return False

    def _display(self, shot, pixbuf):
        self.shot = shot
        self.current = {k: shot[k] for k in ("source", "type", "url", "info")}
        self.info, self.imagecontent = shot["info"], shot["data"]
        self.image_extension, self.pixbuf = shot["extension"], pixbuf
        self.apply_image_size()
        details = f"{pixbuf.get_width()} × {pixbuf.get_height()} px, {len(shot['data']) // 1024} KB"
        if shot.get("upscaled"):
            details += ", upscaled from {} × {}".format(*shot["original"][2:])
            self.upscale_button.add_css_class("accent")
            self.upscale_button.set_tooltip_text("Show original")
        else:
            self.upscale_button.remove_css_class("accent")
            target = self.settings.get_preference("upscale_target") or "1440p"
            self.upscale_button.set_tooltip_text(f"Upscale to {target}")
        self.image.set_tooltip_text(details)
        self.image.set_visible(True)
        self.update_bookmark_button()
        marks = self.browsing is not None and len(self.marks) > 1
        self.back_button.set_sensitive(marks or self.position > 0)
        self.forward_button.set_sensitive(marks or self.position < len(self.views) - 1)

    def step(self, delta):
        """Move through bookmarks when browsing them, else through recent images."""
        if self._is_loading:
            return
        if self.browsing is not None:
            self.browsing = (self.browsing + delta) % len(self.marks)
            self._load_bookmark(delta)
            return
        target = self.position + delta
        if not 0 <= target < len(self.views):
            return
        self.position = target
        shot = self.views[target]
        self._display(shot, decode(shot["data"])[0])
        self._schedule_next_auto_reload()

    def _on_image_error(self, error, message="Could not load the image"):
        print(f"Image loading error: {type(error).__name__}: {message}")
        self.toast_overlay.add_toast(Adw.Toast.new(GLib.markup_escape_text(message)))
        self._finish_loading()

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

    def _file_name(self):
        name = extras.file_name(
            self.current["url"], self.settings.get_preference("file_name_mode"),
            self.settings.get_preference("file_name_custom") or "catgirl", self.image_extension)
        if self.shot and self.shot.get("upscaled"):
            name = f"{os.path.splitext(name)[0]}_{self.shot['upscaled']}.png"
        return name

    def save_to_download_path(self):
        folder = self.settings.get_download_path()
        filename = self._file_name()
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
        name = self._file_name()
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
