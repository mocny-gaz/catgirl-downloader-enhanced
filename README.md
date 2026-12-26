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

## Using it
The window looks like the original. Reload, Download and Bookmark sit together on the left. Everything else is in the menu (top right).

- **Sources:** open the list in the middle. "Add custom source" adds your own. The pen edits any entry. "Reset to default" restores a built-in one, "Delete" removes yours.
- **Source types:** Danbooru and Gelbooru take tags. Catgirl and Waifu take optional tags. Kitsune takes a category. Custom URL takes a link that returns an image or JSON with image links. The app applies your NSFW setting to a custom link only when the reply reports a rating.
- **Tags:** separate with commas. `1girl, hatsune miku` becomes `1girl hatsune_miku`. `-tag` excludes, `~tag` means "either". Click a tag to edit it, drag it or press Ctrl+arrows to reorder. Autocomplete and corrections use real Danbooru data. Nothing changes until you click.
- **More than 2 Danbooru tags:** the app sends the 2 rarest and filters the rest on your computer.
- **Gelbooru:** needs your user ID and API key (gelbooru.com, My Account, Options).
- **Image view:** the app loads the full image and fits it to the window. No scrolling. Smooth downscaling keeps lines clean. Small images stay at their own size unless you enable enlarging in Preferences. Hover to see the resolution.
- **Tags button:** next to the menu. It opens the tag editor for Danbooru and Gelbooru, or the source editor for the others.
- **Download:** one click saves to your folder (Preferences). Name files by image name, a custom name or random.
- **Bookmarks:** the star saves a link without downloading (Ctrl+D). List: menu or Ctrl+B.
- **Stats:** menu, "Images seen", shows SFW and NSFW counts.
- **Anti-repeat:** Preferences switch. Remembers the last 3000 images.

## First time on GitHub
```sh
sudo pacman -S --needed git github-cli unzip
gh auth login
git config --global user.name "YOUR NAME"
git config --global user.email "YOU@users.noreply.github.com"
cd ~/Downloads/catgirl-downloader-enhanced
gh repo create catgirl-downloader-enhanced --public --source=. --remote=origin --push
./install.sh
python compiler.py publish
```
At `gh auth login` choose GitHub.com, HTTPS, Yes, "Login with a web browser". Copy the code it shows and paste it in the browser. The repository must be public for in-app updates. At publish, type the tag it asks for (`v1.0.0`).

## Settings
Preferences holds the NSFW mode, save folder, file names and accounts. Data lives in `~/.config/catgirldownloader/`: `config.json` (readable only by you), `presets.json`, `bookmarks.json`, `stats.json`, `history.json`. Updates never touch this folder. You can also set `DANBOORU_LOGIN` with `DANBOORU_API_KEY`, or `GELBOORU_USER_ID` with `GELBOORU_API_KEY`.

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

## New releases
Change the version in project.json, meson.build and CHANGELOG.md. Then commit, `git push` and `python compiler.py publish`. Publishing also accepts `GH_TOKEN` or `GITHUB_TOKEN` in place of `gh auth login`.

## Patches
Later changes arrive as patches. Run `git apply --check patches/NAME.patch`, then `git apply patches/NAME.patch`.

## Troubleshooting
- **Old app opens:** close it fully, then start again. Log out once if the menu still shows the old entry.
- **Gelbooru error:** add user ID and API key.
- **No image matches:** remove a tag or check the NSFW mode.
- **Update button says to install:** run `./install.sh`.

## Development
`python -m unittest discover -s tests`. App code is in `src/`, UI in `data/ui/`, launcher in `packaging/`. Read HANDOFF.md for design notes. Upstream's blocked tags stay blocked for every booru source, and child-tagged posts are skipped unless rated general.
