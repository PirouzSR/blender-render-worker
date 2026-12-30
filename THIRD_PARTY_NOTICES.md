# Third-party notices

The code in this repository is under [GPL-3.0-or-later](LICENSE). The container image adds the programs below,
unchanged, under their own licences. The licence texts are inside the image at the places named here.

| Component | Licence | In the image | Source code |
|---|---|---|---|
| Blender 5.2.6 | GPL-3.0-or-later, with parts under other licences | `/opt/blender/license/` | [blender-5.2.6.tar.xz](https://download.blender.org/source/blender-5.2.6.tar.xz); the libraries built into it, among them FFmpeg, x264 and FFTW: [blender-with-libraries-5.2.0.tar.xz](https://download.blender.org/source/blender-with-libraries-5.2.0.tar.xz), as there is no such archive for 5.2.6 |
| FFmpeg 7.1 from Debian, built with x264 | GPL-2.0-or-later | `/usr/share/doc/ffmpeg/copyright` | [Debian source package](https://sources.debian.org/src/ffmpeg/) |
| Sofia Sans, SemiBold and ExtraBold | OFL-1.1 | `/opt/render-worker/Sofia-Sans-OFL.txt` | [lettersoup/Sofia-Sans](https://github.com/lettersoup/Sofia-Sans/tree/9a1f0ba30f0139b011f9e69c9c462728fa5ef725) |
| Python 3.13 | PSF-2.0 | `/usr/local/lib/python3.13/LICENSE.txt` | [python.org](https://www.python.org/downloads/source/) |
| FastAPI, Uvicorn, Pydantic, fontTools and what they need | MIT, BSD and similar | `/usr/local/lib/python3.13/site-packages/*.dist-info/` | [PyPI](https://pypi.org), versions in `worker/requirements.txt` |
| Debian 13 and its libraries | various | `/usr/share/doc/*/copyright` | [Debian snapshot archive](https://snapshot.debian.org) |

This prints the exact version and source package of everything that comes from Debian:

```bash
docker run --rm ghcr.io/pirouzsr/blender-render-worker:latest dpkg-query -W -f '${Package} ${Version} ${source:Package} ${source:Version}\n'
```

If you cannot get the source code of a component from the places above, open an issue; it will then be provided.

The image contains no NVIDIA software. The driver comes from the host.

Blender is a registered trademark of the Blender Foundation. TrueNAS is a trademark of iXsystems, Inc. NVIDIA is a
trademark of NVIDIA Corporation.
