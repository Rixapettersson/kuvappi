# Kuvappi

Version 0.7.0

Opens a folder or memory card of RAW photos, edits them without changing the originals, and exports finished JPEGs.

## Install

1. Open a terminal and install what Kuvappi needs:

   | System | Command |
   |---|---|
   | CachyOS, Arch | `sudo pacman -S --needed git` |
   | Fedora | `sudo dnf install git` |
   | Ubuntu 24.04 or newer, Linux Mint 22, Debian 13 | `sudo apt install git python3-venv libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxkbcommon-x11-0` |

2. Install Kuvappi, for your user only:

       git clone https://github.com/Rixapettersson/kuvappi
       bash kuvappi/install.sh

   From a zip, unpack it and run `bash install.sh` in its folder instead. If something is still missing, the installer says what to install.
3. Open **Kuvappi** from the application menu.

It needs Python 3.12 to 3.15 and a 64-bit Intel or AMD computer. Ubuntu 22.04 and Debian 12 have an older Python, so it can't be installed there. It has been tested on Ubuntu 24.04 and 26.04, Debian 13 and Fedora 45.

If the app stops opening after a big system update, install it again from the newest version. To remove the program, run `bash install.sh --remove`; your events and looks stay.

## Update

When a newer version is on GitHub, an **Update** button appears on the start page and in the toolbar. Click it, keep working while the new version installs, and click **Restart** when you're ready. Your edits are saved and the same event opens again. If an update fails or is interrupted, the version you have stays as it was.

No account is needed.

To update by hand, run `bash install.sh` from a newer copy of the source.

## Use

1. **New event**: name it and choose the card or folder.
2. **Pick best**: the app looks through the photos and picks the best ones. See below.
3. Double-click a photo to edit it. Exposure 0 is the brightness of the camera's own JPEG.
4. **Looks**: tick the photos you want, or **Select all** above them, then choose a look from **Apply a look**. A click on a look in the list on the left does the same. **Save as a look** keeps your own settings. A look never includes exposure, white balance or crop.
5. **Export**: full-size JPEGs, by default into the event's own `JPEG` folder. They are named `<event>_1.jpg`, `<event>_2.jpg` and so on, in the order they were taken.

| Key | |
|---|---|
| Left, Right | previous and next photo |
| P | pick the selected photos, or leave them out |
| B | before / after split; hold Space for only the unedited photo |
| Z or double-click | 100% |
| R | crop |
| G, E | gallery, editor |
| Ctrl+Z, Ctrl+Shift+Z | undo, redo |
| Ctrl+A, Ctrl+E | select all, export |

Double-click a slider's name to reset it.

## Picking

Photos taken close together that look alike form a **situation**, and a situation is split into **views** where the framing changes. Choose one of two:

- **The best of each view**: the sharpest photo with open eyes, or two from views of ten or more photos.
- **Every good photo**: everything that is sharp, bright enough and has open eyes.

Blurry, shaken and much too dark photos aren't picked, nor are ones where the faces are out of focus. If every photo of a view has closed eyes, the best one is picked anyway and marked **Eyes closed?**. Small faces in group photos count too; blurry people in the background don't. Looking down can look like closed eyes.

Picked photos have a green frame and a tick. The list in the toolbar shows all, picked, not picked, or the ones **to check**: doubtful picks, and views that nothing was picked from. Your own choices stay when you pick again, and Ctrl+Z undoes. To give all picks the same look, choose **Picked** in the toolbar list, tick **Select all** and choose a look. **Select all** only takes the photos that are shown.

Everything runs on your computer. Nothing is uploaded, moved or deleted. The app only uses the internet to check GitHub for a newer version and to download it.

## Where things are

- `Pictures/<event>/<event>.photoevent`: the edits, saved as you work. The previous save is beside it as `.bak`.
- `Pictures/<event>/JPEG/`: exports. An existing file is never replaced. A later export into the same folder continues from the highest number, so a photo exported again gets a new number and the older file stays.
- `~/.local/share/kuvappi/looks/`: your looks, one small file each.
- RAW files are only opened for reading. If they're on a card, keep the card connected while you edit, or copy them to the computer first.

## Not in this version

Matching photos to each other, copying from the card, lens corrections, a Windows installer.

## For development

Versions before 0.6 were called photo-app. `install.sh` and `oldname.py` move what they left behind, and `photoapp/__init__.py` is there only so that installed 0.5 versions find their update. Leave it as it is.

`kuvappi/engine.py` develops, `denoise.py` removes noise, `rawio.py` reads files, `project.py` stores events, `picking.py` and `faces.py` choose the best photos, `update.py` gets new versions, `ui/` is the window. Only `ui/` depends on the window. `project.py` keeps fields it doesn't know, so new ones can be added without breaking old events.

The update button compares `__version__` in `kuvappi/__init__.py` on `main` with its own, so raise it in every change that should reach users. `install.sh` builds a version beside the old one in `~/.local/opt/kuvappi` and replaces the start script last. The button is hidden when the app runs from source.

    RAW_DIR=/folder/with/arw python -m pytest tests
