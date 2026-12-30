# Build from the root of the repository:
#   docker build --platform linux/amd64 -f worker/Dockerfile -t blender-render-worker:dev .
# Blender publishes no Linux build for ARM, so the image exists for amd64 only.

# Unpacking needs no amd64 machine.
FROM --platform=$BUILDPLATFORM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS blender
RUN apt-get update && apt-get install -y --no-install-recommends xz-utils && rm -rf /var/lib/apt/lists/*
# Version and checksum belong together: https://download.blender.org/release/Blender5.2/blender-5.2.6.sha256
ADD --checksum=sha256:cb46b4a3f2cb033e4a1813d024ca5b184bd8738194e5aca8e6d313cd8a4cde4e \
    https://download.blender.org/release/Blender5.2/blender-5.2.6-linux-x64.tar.xz /blender.tar.xz
RUN mkdir /opt/blender && tar -xJf /blender.tar.xz -C /opt/blender --strip-components=1 --no-same-owner

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
# X11, EGL and GL are what Blender and NVIDIA's driver link against; the driver itself comes from the
# host. No Vulkan packages: Blender runs on OpenGL here, and Mesa's software Vulkan could stand in for a
# broken GPU without anyone noticing.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates ffmpeg tini \
        libegl1 libgl1 libglx0 libgomp1 libice6 libopengl0 libsm6 libx11-6 libxext6 libxfixes3 libxi6 \
        libxkbcommon0 libxrender1 libxxf86vm1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1001 worker \
    && useradd --uid 1001 --gid 1001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin worker \
    && install -d -o 1001 -g 1001 /workspace

COPY --from=blender /opt/blender /opt/blender
COPY worker/requirements.txt /tmp/requirements.txt
RUN ln -s /opt/blender/blender /usr/local/bin/blender \
    && pip install --no-cache-dir --no-compile --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY LICENSE THIRD_PARTY_NOTICES.md /opt/render-worker/
COPY worker/egl /opt/render-worker/egl
COPY scenes /opt/render-worker/scenes
# The licence stays out of the font folder: libass opens every file there and would log an error for each film.
COPY assets/fonts/OFL.txt /opt/render-worker/Sofia-Sans-OFL.txt
COPY assets/fonts/*.ttf /opt/render-worker/fonts/
COPY worker/app /opt/render-worker/worker/app

ENV PYTHONPATH=/opt/render-worker/worker \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WORKSPACE_ROOT=/workspace \
    NVIDIA_DRIVER_CAPABILITIES=all

# The source also links the package on GitHub to the repository, so that CI may publish to it.
LABEL org.opencontainers.image.source="https://github.com/PirouzSR/blender-render-worker" \
      org.opencontainers.image.title="Blender render worker" \
      org.opencontainers.image.description="Turns a JSON brief into a finished, checked vertical video with Blender and FFmpeg" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"

WORKDIR /opt/render-worker/worker
USER 1001:1001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --start-interval=5s --retries=3 \
    CMD ["python", "-m", "app.healthcheck"]
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "app"]
