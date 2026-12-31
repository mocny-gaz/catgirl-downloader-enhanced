# Handoff (2026-12-24)

## Goal
Enhanced Nyarch Catgirl Downloader for a user on the newest Nyarch (pacman package `catgirldownloader` from nyarch-repo). Delivered first as a full repository zip. Every later change is a unified Git patch in `patches/`, naming its base commit, with tests.

## User rules
- Be efficient with usage. Keep own scripts lean.
- Simple language, short sentences, no em dashes.
- Publishing auth: gh session, then GH_TOKEN, then GITHUB_TOKEN. Never hardcode keys.
- The Danbooru API key is not in this repo. Put it only in a private handoff file outside the repo, and only when the user says they move to another chat.
- The user creates the GitHub repository once a version is acceptable. First time using GitHub from Linux, give exact commands (README, First time on GitHub).
- Updates come from GitHub Releases. No signatures required.

## State
Done: tag editor, autocomplete, corrections, client filtering past the 2 tag limit, Gelbooru, original size, one click save, bookmarks, stats, anti-repeat, updater with rollback, compiler.py, tests.

Verified on Ubuntu 24.04 (GTK 4.14, libadwaita 1.5, Python 3.12, Xvfb) against a local fake server: build, user install, tag flow, save, bookmark, Gelbooru fetch, preferences, update dialog, unit tests.

Not verified: live Danbooru, Gelbooru and GitHub APIs; a real Nyarch desktop; `install.sh` with pacman; `publish` uploading; drag and drop by hand.

- Round 2 (patches/0002): original layout, source chooser with add and edit (`presets.py`, `presetwindow.py`, `custom.py`), Gtk.FileDialog folder picker, fit to window with trilinear downscaling (`imageview.py`; the user wants full images fitted, never scrolling), Tags button next to the menu. Not verified: 125% or 150% scale, tag search on nekos.moe and the waifu proxy (`IncludedTags`).

## Round 3 (1.1.0, repository https://github.com/mocny-gaz/catgirl-downloader-enhanced)
- The user's repository exists. Deliver changes as patches against their HEAD: pull first, they edit README on GitHub. Keep their edits.
- Author patches as `mocny-gaz <krystian.polst@gmail.com>`, never as an assistant.
- Error 422 cause: Danbooru turns `random=true` into a `random:N` term that counts toward the 2 tag limit. The app uses a random `page=b<id>` cursor. Never send `random=true`.
- Not verified against live servers: cursor search, waifu tag list and `IncludedTags`, nekos.moe tag search, Gelbooru.

## Round 4 (1.2.0)
- Arrow keys and bookmark browsing in `window.py`. Fingerprint in `imageview.py`, history in `extras.py`, tag cache in `tagcache.py`.
- Gelbooru without a key reads Safebooru. Do not scrape gelbooru.com to get around its key rule.
- Not verified against live servers: Safebooru replies and `pid` paging, Danbooru popular tag download.

## Round 5 (1.3.0)
- `upscale.py` runs the official realesrgan-ncnn-vulkan build (pinned URL and SHA-256), installed from Settings into the data folder. `CATGIRL_UPSCALER` overrides the program path.
- `preload.py` holds the preload queue (strict and loose rules, tested without GTK).
- Verified with software Vulkan (llvmpipe). Not verified on a real graphics card. The user's laptop is hybrid Intel and NVIDIA; ncnn picks the discrete GPU by default.

## Map
- `src/tags.py` parsing, query plan, filters. `src/danbooru_api.py` API and corrections.
- `src/tageditor.py`, `src/bookmarks*.py`, `src/extras.py`, `src/gelbooru.py`, `src/danbooru.py`.
- `src/updater.py`, `src/updatedialog.py`, `packaging/launcher.py`, `compiler.py`.

## Next
Get feedback from the real desktop. Set the repository name (or rely on the origin remote).
