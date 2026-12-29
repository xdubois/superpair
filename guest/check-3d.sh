#!/bin/bash
# Draw and read back a real offscreen OpenGL ES framebuffer via the guest's
# DRM render node. Works over SSH without a desktop login or a display server.
set -euo pipefail
[[ -f /etc/aibox-guest && -b /dev/vda && "$(id -un)" == superpair ]] || exit 64
python3 -I - <<'PY'
from ctypes import CDLL, c_void_p, c_int, c_ubyte, c_uint, c_float, c_char_p, byref
import glob
import os
import re

fr = os.environ.get("AIBOX_LANG") == "fr"

gbm = CDLL("libgbm.so.1")
egl = CDLL("libEGL.so.1")
gl = CDLL("libGLESv2.so.2")
gbm.gbm_create_device.restype = c_void_p
egl.eglGetPlatformDisplay.restype = c_void_p
egl.eglCreateContext.restype = c_void_p
gl.glGetString.restype = c_char_p

def require(ok, stage):
    if not ok:
        raise RuntimeError(f"{stage} (EGL 0x{egl.eglGetError():x})")

def draw():
    framebuffer, color = c_uint(), c_uint()
    gl.glGenFramebuffers(1, byref(framebuffer))
    gl.glBindFramebuffer(0x8D40, framebuffer)    # GL_FRAMEBUFFER
    gl.glGenRenderbuffers(1, byref(color))
    gl.glBindRenderbuffer(0x8D41, color)        # GL_RENDERBUFFER
    gl.glRenderbufferStorage(0x8D41, 0x8056, 2, 2)  # GL_RGBA4
    gl.glFramebufferRenderbuffer(0x8D40, 0x8CE0, 0x8D41, color)
    require(gl.glCheckFramebufferStatus(0x8D40) == 0x8CD5, "Framebuffer")
    gl.glClearColor(c_float(0), c_float(1), c_float(0), c_float(1))
    gl.glClear(0x4000)
    pixel = (c_ubyte * 4)()
    gl.glReadPixels(0, 0, 1, 1, 0x1908, 0x1401, pixel)  # RGBA, unsigned byte
    require(not gl.glGetError() and list(pixel) == [0, 255, 0, 255], "Lecture OpenGL ES" if fr else "OpenGL ES readback")

def probe(path):
    fd = os.open(path, os.O_RDWR)
    device = c_void_p(gbm.gbm_create_device(fd))
    require(device, "GBM")
    display = c_void_p(egl.eglGetPlatformDisplay(0x31D7, device, None))  # EGL_PLATFORM_GBM_KHR
    require(display and egl.eglInitialize(display, None, None), "EGL")
    require(egl.eglBindAPI(0x30A0), "EGL_OPENGL_ES_API")
    # Mesa supports EGL_KHR_no_config_context and EGL_KHR_surfaceless_context.
    attrs = (c_int * 3)(0x3098, 2, 0x3038)
    context = c_void_p(egl.eglCreateContext(display, None, None, attrs))
    require(context and egl.eglMakeCurrent(display, None, None, context), "Contexte OpenGL ES" if fr else "OpenGL ES context")
    renderer = (gl.glGetString(0x1F01) or b"").decode(errors="replace")
    if not renderer or re.search(r"llvmpipe|softpipe|swrast|software|lavapipe|swiftshader", renderer, re.I):
        raise RuntimeError(f"Rendu logiciel ou inconnu ({renderer})" if fr else f"Software or unknown renderer ({renderer})")
    draw()
    result = "lecture du pixel OK" if fr else "pixel readback OK"
    print(f"3D OK · {path} · {renderer} · EGL/GLES {result}")

nodes = sorted(glob.glob("/dev/dri/renderD*"))
if not nodes:
    raise SystemExit("Aucun périphérique /dev/dri/renderD*. Vérifier Virtio 3D et le moteur de rendu de l’hôte."
                     if fr else "No /dev/dri/renderD* device. Check Virtio 3D and the host renderer.")
for path in nodes:
    try:
        probe(path)
        break
    except (OSError, RuntimeError) as error:
        print(f"{path} · {error}")
else:
    raise SystemExit("Accélération 3D indisponible" if fr else "3D acceleration unavailable")
PY
