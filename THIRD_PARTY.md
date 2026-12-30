# Licences of what Kuvappi uses

Kuvappi's own code is licensed under the GNU General Public License, version 3 or later (see `LICENSE`). The parts below were made by others and keep their own licences, all of which can be combined with it.

## Included here

| Part | Licence |
|---|---|
| Face models from Google's MediaPipe, in `kuvappi/models/` | Apache 2.0, see `kuvappi/models/LICENSE` |

## Downloaded by the installer

These come from pypi.org, in the versions that `requirements.txt` names. They aren't in this repository.

| Library | Used for | Licence | Also contains |
|---|---|---|---|
| PySide6 Essentials, shiboken6 | the window | LGPL 3.0, GPL 2.0 or GPL 3.0 | Qt, under the same licences |
| rawpy | reading RAW files | MIT | LibRaw (LGPL 2.1 or CDDL 1.0), Little CMS (MIT), libjpeg-turbo (IJG and BSD), JasPer (JasPer licence), libgomp (GPL 3.0 with the GCC runtime exception) |
| opencv-python-headless | image processing, running the face models | MIT for the package, Apache 2.0 for OpenCV | FFmpeg (LGPL 2.1 or later), OpenBLAS (BSD), and others listed in its `LICENSE-3RD-PARTY.txt` |
| NumPy | calculations | BSD 3-Clause, with parts under 0BSD, MIT and CC0 | OpenBLAS (BSD), and others listed in its `LICENSE.txt` |
| cryptography | checking the signature of updates | Apache 2.0 or BSD 3-Clause | OpenSSL (Apache 2.0) |
| cffi | needed by cryptography | MIT-0 | |
| pycparser | needed by cffi | BSD 3-Clause | |

After installing, the packages and the licence files that came with them are in `~/.local/opt/kuvappi/env-*/lib/python3*/site-packages/`.

When a library is added or its version changes, check its licence and update this list.
