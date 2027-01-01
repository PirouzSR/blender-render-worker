# Third-party notices

The code in this repository is under [GPL-3.0-or-later](LICENSE). The container image adds the programs below,
unchanged, under their own licences. The licence texts are inside the image at the places named here.

| Component | Licence | In the image | Source code |
|---|---|---|---|
| Blender 5.2.6 | GPL-3.0-or-later, with parts under other licences | `/opt/blender/license/` | [blender-5.2.6.tar.xz](https://download.blender.org/source/blender-5.2.6.tar.xz); the libraries built into it, among them FFmpeg, x264 and FFTW: [blender-with-libraries-5.2.0.tar.xz](https://download.blender.org/source/blender-with-libraries-5.2.0.tar.xz), as there is no such archive for 5.2.6 |
| FFmpeg 7.1 from Debian, built with x264 | GPL-2.0-or-later | `/usr/share/doc/ffmpeg/copyright` | [Debian source package](https://sources.debian.org/src/ffmpeg/) |
| Sofia Sans, SemiBold and ExtraBold | OFL-1.1 | `/opt/render-worker/Sofia-Sans-OFL.txt` | [lettersoup/Sofia-Sans](https://github.com/lettersoup/Sofia-Sans/tree/9a1f0ba30f0139b011f9e69c9c462728fa5ef725) |
| Kokoro-82M v1.0, the voice, with the speaker af_heart | Apache-2.0 | `/opt/render-worker/voice/LICENSE-Apache-2.0.txt` | [hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), as ONNX file from [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1). `voices.npz` holds one of the 54 speakers of the original file |
| kokoro-onnx 0.7.0 | MIT | `/usr/local/lib/python3.13/site-packages/kokoro_onnx-0.7.0.dist-info/` | [thewh1teagle/kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) |
| espeak-ng 1.52.0, from the package espeakng-loader 0.2.4 | GPL-3.0-or-later; the package itself MIT | `/opt/render-worker/LICENSE`, `/opt/render-worker/licenses/espeakng-loader-MIT.txt` | [espeak-ng at 4870adf](https://github.com/espeak-ng/espeak-ng/tree/4870adfa25b1a32b4361592f1be8a40337c58d6c), [espeakng-loader](https://github.com/thewh1teagle/espeakng-loader) |
| phonemizer 3.6.0 | GPL-3.0-or-later | `/usr/local/lib/python3.13/site-packages/phonemizer-3.6.0.dist-info/` | [bootphon/phonemizer](https://github.com/bootphon/phonemizer/tree/v3.6.0) |
| ONNX Runtime 1.32.0 | MIT, with parts under other licences | `/usr/local/lib/python3.13/site-packages/onnxruntime/` | [microsoft/onnxruntime](https://github.com/microsoft/onnxruntime/tree/v1.32.0) |
| NumPy 2.6.0 with OpenBLAS | BSD-3-Clause, with parts under other licences | `/usr/local/lib/python3.13/site-packages/numpy-2.6.0.dist-info/` | [numpy/numpy](https://github.com/numpy/numpy/tree/v2.6.0) |
| Python 3.13 | PSF-2.0 | `/usr/local/lib/python3.13/LICENSE.txt` | [python.org](https://www.python.org/downloads/source/) |
| FastAPI, Uvicorn, Pydantic, fontTools and what they and the packages above need | MIT, BSD, Apache-2.0 and similar | `/usr/local/lib/python3.13/site-packages/*.dist-info/` | [PyPI](https://pypi.org), versions in `worker/requirements.txt` |
| Debian 13 and its libraries | various | `/usr/share/doc/*/copyright` | [Debian snapshot archive](https://snapshot.debian.org) |

This prints the exact version and source package of everything that comes from Debian:

```bash
docker run --rm ghcr.io/pirouzsr/blender-render-worker:latest dpkg-query -W -f '${Package} ${Version} ${source:Package} ${source:Version}\n'
```

The table from the sounds of espeak-ng to the letters of the voice in `worker/app/sound/phonemes.py` follows
[misaki](https://github.com/hexgrad/misaki), Apache-2.0.

If you cannot get the source code of a component from the places above, open an issue; it will then be provided.

The image contains no NVIDIA software. The driver comes from the host.

Blender is a registered trademark of the Blender Foundation. TrueNAS is a trademark of iXsystems, Inc. NVIDIA is a
trademark of NVIDIA Corporation.
