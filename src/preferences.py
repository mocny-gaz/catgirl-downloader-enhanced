from gi.repository import GLib
import os
import json
import tempfile

class UserPreferences:
    def __init__(self):
        self._defaults = {
            "nsfw_mode": "Block NSFW",
            "auto_reload_enabled": False,
            "auto_reload_interval": 5,
            "danbooru_tags": "",
            "download_path": "",
            "auto_save_enabled": True,
            "enlarge_small": False,
            "anti_repeat": False,
            "show_stats": False,
            "preload_count": 1,
            "strict_preload": True,
            "auto_upscale": "Off",
            "upscale_target": "1440p",
            "upscale_model": "Fast",
            "file_name_mode": "Image name",
            "file_name_custom": "catgirl",
            "gelbooru_user_id": "",
            "gelbooru_api_key": "",
            "danbooru_login": "",
            "danbooru_api_key": "",
        }
        self.preferences = dict(self._defaults)
        self.directory = os.path.join(GLib.get_user_config_dir(), "catgirldownloader")
        os.makedirs(self.directory, exist_ok=True)
        self.file = os.path.join(self.directory, "config.json")
        if not os.path.exists(self.file):
            f = open(self.file, "w+")
            f.write(json.dumps(self.preferences))
            f.close()
        try:
            f = open(self.file, 'r')
            self.preferences = json.loads(f.read())
            f.close()
            if "preload_count" not in self.preferences and self.preferences.get("preload") is False:
                self.preferences["preload_count"] = 0
            if "file_name_mode" not in self.preferences:  # first run of this version
                self.preferences["auto_save_enabled"] = True
            changed = False
            for k, v in self._defaults.items():
                if k not in self.preferences:
                    self.preferences[k] = v
                    changed = True
            if changed:
                self.set_preference_batch(self.preferences)
        except Exception as e:
            print(e)

    def reload_preferences(self):
        try:
            f = open(self.file, 'r')
            self.preferences = json.loads(f.read())
            f.close()
            for k, v in self._defaults.items():
                if k not in self.preferences:
                    self.preferences[k] = v
        except Exception as e:
            print(e)

    def get_preference(self, key):
        self.reload_preferences()
        if key in self.preferences:
            return self.preferences[key]
        else:
            return None
    def get_download_path(self):
        """Return the folder images are saved to, falling back to the user's Downloads folder."""
        path = self.get_preference("download_path")
        if isinstance(path, str) and path and os.path.isdir(path):
            return path
        download_dir = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if download_dir:
            return download_dir
        return os.path.expanduser("~")

    def get_auto_save_enabled(self) -> bool:
        enabled = self.get_preference("auto_save_enabled")
        if isinstance(enabled, bool):
            return enabled
        if isinstance(enabled, str):
            return enabled.lower() in ("1", "true", "yes", "on")
        return False

    def set_preference(self, key, value):
        self.preferences[key] = value
        self._write()

    def set_preference_batch(self, prefs: dict):
        self.preferences = prefs
        self._write()

    def _write(self):
        """Atomic, owner readable only, because the file can hold an API key."""
        try:
            handle, temporary = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
            with os.fdopen(handle, "w") as file:
                file.write(json.dumps(self.preferences))
            os.replace(temporary, self.file)
        except Exception as e:
            print(e)
