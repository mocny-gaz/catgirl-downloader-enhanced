import os
import threading

from gi.repository import Adw, GLib, Gtk

from . import updater


def open_update_dialog(window):
    dialog = Adw.Window(title="Updates", transient_for=window, modal=True, default_width=420)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                   margin_top=12, margin_bottom=18, margin_start=18, margin_end=18)
    label = Gtk.Label(wrap=True, xalign=0, max_width_chars=50)
    progress = Gtk.ProgressBar(visible=False)
    buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
    install = Gtk.Button(label="Update", visible=False)
    install.add_css_class("suggested-action")
    restore = Gtk.Button(label="Restore previous", visible=False)
    buttons.append(restore)
    buttons.append(install)
    for widget in (label, progress, buttons):
        body.append(widget)
    box.append(Gtk.HeaderBar())
    box.append(body)
    dialog.set_content(box)
    dialog.label, dialog.install_button = label, install
    dialog.present()

    info = updater.manifest()
    root = updater.install_root()
    if not info or not root:
        label.set_label("Updates need the per-user install. Run ./install.sh from the repository.")
        return dialog
    current, repository = info["version"], info.get("repository")
    previous = updater.previous_version(root)
    restore.set_visible(bool(previous))
    state = {}

    def run(work, done):
        def thread():
            try:
                result, error = work(), None
            except (updater.UpdateError, OSError, ValueError) as problem:
                result, error = None, str(problem)
            GLib.idle_add(lambda: done(result, error) and False)
        threading.Thread(target=thread, daemon=True).start()

    def checked(release, error):
        if error:
            label.set_label(f"Installed version: {current}\n{error}")
        elif not release:
            label.set_label(f"Installed version: {current}\nNo release is published yet.")
        elif updater.version_key(release["version"]) <= updater.version_key(current):
            label.set_label(f"Installed version: {current}\nYou have the latest version.")
        else:
            state["release"] = release
            label.set_label(f"Installed version: {current}\nAvailable version: "
                            f"{release['version']}\n\n{release['notes'][:600]}")
            install.set_visible(True)

    def show_progress(fraction):
        GLib.idle_add(lambda: progress.set_fraction(fraction) and False)

    def installed(version, error):
        progress.set_visible(False)
        if error:
            label.set_label(f"Update failed. {error}")
            install.set_sensitive(True)
        else:
            install.set_visible(False)
            restore.set_visible(bool(updater.previous_version(root)))
            label.set_label(f"Version {version} is installed. Close and open the app to use it.")

    def work():
        release = state["release"]
        archive = updater.download(release, root, show_progress)
        try:
            runtime = {"gtk": (Gtk.get_major_version(), Gtk.get_minor_version()),
                       "adw": (Adw.get_major_version(), Adw.get_minor_version())}
            return updater.install(archive, root, release["version"], runtime)
        finally:
            os.remove(archive)

    def on_install(_button):
        install.set_sensitive(False)
        progress.set_visible(True)
        label.set_label("Downloading and verifying the update.")
        run(work, installed)

    def on_restore(_button):
        try:
            version = updater.rollback(root)
            label.set_label(f"Version {version} is restored. Close and open the app to use it.")
        except (updater.UpdateError, OSError) as error:
            label.set_label(str(error))

    install.connect("clicked", on_install)
    restore.connect("clicked", on_restore)
    if repository:
        label.set_label(f"Installed version: {current}\nChecking for updates.")
        run(lambda: updater.latest_release(repository), checked)
    else:
        label.set_label(f"Installed version: {current}\nNo update repository is configured. "
                        "Set it in project.json and reinstall.")
    return dialog
