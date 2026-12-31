import threading
import os
from gi.repository import Gtk, Gio, GLib, Adw
from .preferences import UserPreferences
from .types import NSFWOption
from .extras import NAME_MODES
from . import upscale

@Gtk.Template(resource_path='/moe/nyarchlinux/catgirldownloader/../data/ui/preferences.ui')
class PreferencesWindow(Adw.PreferencesWindow):
    __gtype_name__ = 'PreferencesWindow'

    nsfw_dropdown = Gtk.Template.Child("nsfw_dropdown")
    auto_reload_seconds = Gtk.Template.Child("auto_reload_seconds")
    download_path_row = Gtk.Template.Child("download_path_row")
    download_path_button = Gtk.Template.Child("download_path_button")
    auto_save_switch = Gtk.Template.Child("auto_save_switch")
    danbooru_login = Gtk.Template.Child("danbooru_login")
    danbooru_key = Gtk.Template.Child("danbooru_key")

    def __init__(self, window, **kwargs):
        super().__init__(**kwargs)
        self.window = window
        self.settings = UserPreferences()

        self._nsfw_options = [option.value for option in NSFWOption]

        model = Gtk.StringList.new(self._nsfw_options)
        self.nsfw_dropdown.set_model(model)

        current = self.settings.get_preference("nsfw_mode") or NSFWOption.BLOCK_NSFW
        try:
            index = self._nsfw_options.index(current)
        except ValueError:
            index = 0
        self.nsfw_dropdown.set_selected(index)

        self.nsfw_dropdown.connect("notify::selected", self.on_nsfw_change)

        seconds = self.settings.get_preference("auto_reload_interval")
        try:
            seconds = int(seconds) if seconds is not None else 30
        except Exception:
            seconds = 30
        if seconds < 1:
            seconds = 1
        self.auto_reload_seconds.set_value(seconds)
        self.auto_reload_seconds.connect("value-changed", self.on_auto_reload_seconds_change)

        for row, key in ((self.danbooru_login, "danbooru_login"),
                         (self.danbooru_key, "danbooru_api_key")):
            row.set_text(self.settings.get_preference(key) or "")
            row.connect("changed", lambda r, k=key: self.settings.set_preference(k, r.get_text().strip()))

        self.set_title("Settings")
        self._add_extras()
        self.update_download_path_row()
        self.download_path_button.connect("clicked", self.on_choose_download_path)

        self.auto_save_switch.set_active(self.settings.get_auto_save_enabled())
        self.auto_save_switch.connect("notify::active", self.on_auto_save_toggle)

    def _add_extras(self):
        page = self.nsfw_dropdown.get_ancestor(Adw.PreferencesPage)
        view = Adw.PreferencesGroup(title="Viewing and saving")
        for key, title in (("enlarge_small", "Enlarge small images to fill the window"),
                           ("anti_repeat", "Avoid repeated images"),
                           ("show_stats", "Count images seen")):
            row = Adw.SwitchRow(title=title, active=bool(self.settings.get_preference(key)))
            row.connect("notify::active", self._on_switch, key)
            view.add(row)
        mode = Adw.ComboRow(title="Saved file names", model=Gtk.StringList.new(list(NAME_MODES)))
        stored = self.settings.get_preference("file_name_mode")
        mode.set_selected(NAME_MODES.index(stored) if stored in NAME_MODES else 0)
        mode.connect("notify::selected", lambda r, _: self.settings.set_preference(
            "file_name_mode", NAME_MODES[r.get_selected()]))
        view.add(mode)
        gelbooru = Adw.PreferencesGroup(title="Gelbooru account (optional, without it: Safebooru)")
        for group, key, row in (
                (view, "file_name_custom", Adw.EntryRow(title="Custom file name")),
                (gelbooru, "gelbooru_user_id", Adw.EntryRow(title="User ID")),
                (gelbooru, "gelbooru_api_key", Adw.PasswordEntryRow(title="API key"))):
            row.set_text(self.settings.get_preference(key) or "")
            row.connect("changed", lambda r, k=key: self.settings.set_preference(k, r.get_text().strip()))
            group.add(row)
        page.add(view)
        self._add_upscaling(page)
        page.add(gelbooru)

    def _add_upscaling(self, page):
        upscaling = Adw.PreferencesGroup(title="Upscaling (Real-ESRGAN, runs on your computer)")
        for key, title, subtitle, choices, default in (
                ("auto_upscale", "Automatic upscaling",
                 "Images with a shorter side below this are upscaled to it", ("Off", *upscale.PRESETS), "Off"),
                ("upscale_target", "Upscale button size", "For the button next to the star",
                 tuple(upscale.PRESETS), "1440p"),
                ("upscale_model", "Quality", "Best is much slower", upscale.MODELS, "Fast")):
            row = Adw.ComboRow(title=title, subtitle=subtitle, model=Gtk.StringList.new(list(choices)))
            stored = self.settings.get_preference(key)
            row.set_selected(choices.index(stored if stored in choices else default))
            row.connect("notify::selected", self._on_choice, key, choices)
            upscaling.add(row)
        self.upscaler_row = Adw.ActionRow(title="Upscaler program")
        self.install_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.install_button.connect("clicked", self._install_upscaler)
        self.upscaler_row.add_suffix(self.install_button)
        self._show_upscaler()
        upscaling.add(self.upscaler_row)

        preloading = Adw.PreferencesGroup(title="Preloading")
        count = Adw.SpinRow.new_with_range(0, 10, 1)
        count.set_title("Images to preload")
        stored = self.settings.get_preference("preload_count")
        count.set_value(1 if stored is None else stored)
        count.connect("notify::value", lambda r, _: self._store("preload_count", int(r.get_value())))
        strict = Adw.SwitchRow(
            title="Strict preload (experimental)",
            subtitle="Changing source or tags drops preloaded images. Off keeps them, only new ones follow.",
            active=self.settings.get_preference("strict_preload") is not False)
        strict.connect("notify::active", lambda r, _: self._store("strict_preload", r.get_active()))
        preloading.add(count)
        preloading.add(strict)
        page.add(upscaling)
        page.add(preloading)

    def _store(self, key, value):
        self.settings.set_preference(key, value)
        if self.window is not None:
            self.window._settings_changed()

    def _on_choice(self, row, _, key, choices):
        value = choices[row.get_selected()]
        self._store(key, value)
        if key == "auto_upscale" and value != "Off" and not upscale.binary():
            self.add_toast(Adw.Toast.new("Press Install below to enable upscaling"))

    def _show_upscaler(self, note=None):
        installed = bool(upscale.binary())
        self.upscaler_row.set_subtitle(note or ("Installed" if installed else "Not installed. 47 MB download."))
        self.install_button.set_label("Reinstall" if installed else "Install")
        self.install_button.set_sensitive(True)

    def _install_upscaler(self, _button):
        self.install_button.set_sensitive(False)
        self.upscaler_row.set_subtitle("Downloading")
        state = {"shown": -1}

        def progress(fraction):
            percent = int(fraction * 100)
            if percent != state["shown"]:
                state["shown"] = percent
                GLib.idle_add(lambda: self.upscaler_row.set_subtitle(f"Downloading {percent}%") and False)

        def work():
            try:
                upscale.install(progress)
                note = None
            except upscale.UpscaleError as error:
                note = str(error)
            except Exception as error:
                print(f"Upscaler install failed: {error}")
                note = "Download failed. Check your connection and try again."
            GLib.idle_add(lambda: self._show_upscaler(note) and False)

        threading.Thread(target=work, daemon=True).start()

    def _on_switch(self, row, _, key):
        self.settings.set_preference(key, row.get_active())
        if key == "enlarge_small" and self.window is not None:
            self.window.apply_image_size()
        if key == "show_stats" and self.window is not None:
            self.window._update_stats()

    def update_download_path_row(self):
        path = self.settings.get_download_path()
        self.download_path_row.set_subtitle(path)
        self.download_path_button.set_label(os.path.basename(path) or path)

    def on_choose_download_path(self, button):
        dialog = Gtk.FileDialog(title="Select download folder", modal=True)
        dialog.set_initial_folder(Gio.File.new_for_path(self.settings.get_download_path()))
        dialog.select_folder(self, None, self.on_folder_chosen)

    def on_folder_chosen(self, dialog, result):
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error:
            return  # cancelled
        if folder.get_path():
            self.settings.set_preference("download_path", folder.get_path())
            self.update_download_path_row()
        else:
            self.add_toast(Adw.Toast.new("That folder is not on this computer"))

    def on_auto_save_toggle(self, switch, _):
        self.settings.set_preference("auto_save_enabled", bool(switch.get_active()))

    def on_nsfw_change(self, dropdown, _):
        index = dropdown.get_selected()
        if index is None or index < 0 or index >= len(self._nsfw_options):
            return
        value = self._nsfw_options[index]
        self.settings.set_preference("nsfw_mode", value)
        if self.window is not None:
            self.window._settings_changed()

    def on_auto_reload_seconds_change(self, spin):
        seconds = int(spin.get_value())
        if seconds < 1:
            seconds = 1
        self.settings.set_preference("auto_reload_interval", seconds)
        if self.window is not None and hasattr(self.window, "set_auto_reload_interval"):
            self.window.set_auto_reload_interval(seconds)

