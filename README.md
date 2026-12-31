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
Left: back, forward, reload, download, bookmark. Right: tags (magnifier) and the menu.

- **Sources:** open the list in the middle. "Add custom source" adds your own. The pen edits any entry. "Reset to default" restores a built-in one, "Delete" removes yours.
- **Source types:** Danbooru and Gelbooru take tags. Catgirl and Waifu take optional tags. Kitsune takes a category. Custom URL takes a link that returns an image or JSON with image links. The app applies your NSFW setting to a custom link only when the reply reports a rating.
- **Tags:** the magnifier opens the tag editor. Separate tags with commas. `1girl, hatsune miku` becomes `1girl hatsune_miku`. `-tag` excludes, `~tag` means "either". Click a tag to edit it, drag it or press Ctrl+arrows to reorder. Nothing changes until you click.
- **Suggestions:** Danbooru and Gelbooru use Danbooru tag data. Waifu uses its tag list, Kitsune its categories. Catgirl uses Danbooru names, which nekos.moe may not have. Press Tab or click.
- **More than 2 Danbooru tags:** the app sends the 2 rarest and filters the rest on your computer.
- **Gelbooru:** its API needs your user ID and API key (gelbooru.com, My Account, Options). Without them the source uses Safebooru: same tag style, safe images only.
- **Image view:** the app loads the original file and fits it to the window. No scrolling. It resamples again when you resize. Hover to see the resolution.
- **Fast suggestions:** tags are saved in `~/.cache/catgirldownloader/tags.json`, so suggestions appear at once and work offline.
- **Speed:** connections stay open and one search serves up to 10 images.
- **Preloading:** choose 0 to 10 images in Settings. Strict preload (experimental, on by default) drops them when you change source or tags. Off keeps them and only new ones follow. Changing the NSFW mode or upscaling settings always drops them.
- **Upscaling:** uses Real-ESRGAN on your graphics card (Vulkan). Press Install under Settings, Upscaling (47 MB, official GitHub release by xinntao, checksum verified). The button next to the star (Ctrl+U) upscales to your chosen size, and a second click restores the original. Automatic upscaling enlarges images whose shorter side is below 720p, 1080p, 1440p or 4K, preloads included. One pass enlarges at most 4 times. Animated images are skipped. Upscaled images save as PNG.
- **History:** the buttons or the Left and Right keys go through the current image and the 5 before it. Right on the newest image loads a new one.
- **Download:** one click saves to your folder (Settings). Name files by image name, a custom name or random.
- **Bookmarks:** the star saves a link without downloading (Ctrl+D). List: menu or Ctrl+B. Choose with Up and Down, press Enter, then browse with Left and Right. Esc goes back.
- **Image counter:** off by default. Turn on "Count images seen" in Settings, then open the menu.
- **Anti-repeat:** Settings switch. Remembers the last 3000 images, including re-uploaded or resized copies, identical files and variants of one post.

## Settings
Settings holds the NSFW mode, save folder, file names and accounts. Data lives in `~/.config/catgirldownloader/`: `config.json` (readable only by you), `presets.json`, `bookmarks.json`, `stats.json`, `history.json`. Updates never touch this folder. You can also set `DANBOORU_LOGIN` with `DANBOORU_API_KEY`, or `GELBOORU_USER_ID` with `GELBOORU_API_KEY`.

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
