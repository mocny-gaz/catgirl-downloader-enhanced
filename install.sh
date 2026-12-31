#!/bin/sh
# One command install for Arch and Nyarch. Run as your normal user.
set -e
cd "$(dirname "$0")"
if command -v pacman >/dev/null; then
    missing=$(pacman -T base-devel git meson glib2-devel gettext python python-gobject \
        python-requests gtk4 libadwaita vulkan-icd-loader gcc-libs || true)
    [ -z "$missing" ] || sudo pacman -S --needed $missing
fi
exec python3 compiler.py install
