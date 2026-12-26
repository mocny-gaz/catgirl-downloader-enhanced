# Catgirl Downloader Enhanced

A full copy of [NyarchLinux/CatgirlDownloader](https://github.com/NyarchLinux/CatgirlDownloader) 0.6.1 (commit 83291b0) with extra features. The app has no plugin API, so the features are built into the source. License: GPL-3.0-or-later (see COPYING).

## Install (Nyarch and Arch)
```sh
unzip catgirl-downloader-enhanced.zip
cd catgirl-downloader-enhanced
./install.sh
```
Close any open Catgirl Downloader, then start it from the app menu.

The installer puts the app in `~/.local`. Your pacman package `catgirldownloader` stays untouched. Remove this copy with `python compiler.py uninstall`.

## Features
- **Tags:** separate with commas. `1girl, hatsune miku` becomes `1girl hatsune_miku`. `-tag` excludes, `~tag` means "either". Click a tag to edit it, drag it or press Ctrl+arrows to reorder.
- **Autocomplete:** real Danbooru data. Use Up, Down, Enter or Tab, or click.
- **Correction:** unknown tags get a `?` and suggestions such as `black_hair` for `blackhair`. Nothing changes until you click.
- **More than 2 tags:** Danbooru limits free accounts to 2. The app sends the 2 rarest and filters the rest on your computer.
- **Gelbooru:** needs your user ID and API key (gelbooru.com, My Account, Options). It shares your tag list. Autocomplete uses Danbooru tag data.
- **Original size:** one image pixel per screen pixel at 100% display scale. Large images scroll. Turn off in Preferences to fit the window.
- **One click save:** the download button saves to your chosen folder. Name files by image name, a custom name or random. Existing files are never overwritten.
- **Bookmarks:** the star saves a link without downloading (Ctrl+D). Open the list with Ctrl+B.
- **Stats:** the header number counts images shown. Click it for SFW and NSFW counts.
- **Anti-repeat:** Preferences switch. Remembers the last 3000 images (about 45 KB).

## Settings
Preferences holds the NSFW mode, save folder, file names and accounts. Data lives in `~/.config/catgirldownloader/`: `config.json` (readable only by you), `bookmarks.json`, `stats.json`, `history.json`. Updates never touch this folder. You can also set `DANBOORU_LOGIN` with `DANBOORU_API_KEY`, or `GELBOORU_USER_ID` with `GELBOORU_API_KEY`.

## Updates
Menu, Check for Updates. It reads your GitHub Releases, verifies SHA-256, file hashes and Python syntax, then switches versions. Restart the app. "Restore previous" or `catgirldownloader --rollback` goes back. Two failed starts restore the old version automatically.

The update repository comes from your `origin` remote when you build. Without one, set `"repository": "owner/name"` in project.json.

## Compiler
| Command | Action |
|---|---|
| `python compiler.py check` | Syntax, tools, module imports, widget ids, versions, secrets, tests |
| `python compiler.py compile [--clean]` | Meson build to `build/dist/*.tar.gz` plus `.sha256` |
| `python compiler.py install` / `uninstall` | User install |
| `python compiler.py publish [--dry-run] [--notes FILE]` | GitHub release, asks before sending |
| `python compiler.py pull [--check] [--strategy ff\|rebase\|merge]` | Safe sync, never resets |

## Publish your repository
```sh
git remote add origin https://github.com/OWNER/catgirl-downloader-enhanced.git
git push -u origin main
python compiler.py publish --dry-run
python compiler.py publish
```
Sign in with `gh auth login` (`sudo pacman -S github-cli`), or set `GH_TOKEN` or `GITHUB_TOKEN`. For a new version, change project.json, meson.build and CHANGELOG.md, commit and push.

## Patches
Later changes arrive as patches. Run `git apply --check patches/NAME.patch`, then `git apply patches/NAME.patch`.

## Troubleshooting
- **Old app opens:** close it fully, then start again. Log out once if the menu still shows the old entry.
- **Gelbooru error:** add user ID and API key.
- **No image matches:** remove a tag or check the NSFW mode.
- **Update button says to install:** run `./install.sh`.

## Development
`python -m unittest discover -s tests`. App code is in `src/`, UI in `data/ui/`, launcher in `packaging/`. Read HANDOFF.md for design notes. Upstream's blocked tags stay blocked for every booru source, and child-tagged posts are skipped unless rated general.
