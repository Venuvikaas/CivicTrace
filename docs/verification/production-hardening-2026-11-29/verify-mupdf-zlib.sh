#!/usr/bin/env bash
set -euo pipefail
linux_root=/home/venuvikaas/civictrace-linux-acceptance-20261121
. "$linux_root/runtime-env.sh"
case "${1:-api}" in
  api) image=sha256:8b372a88fd02173afea8967e0d99852a00b6a46f4a0921e4b42b77197c2fb01e ;;
  api-openssl-fixture) image=sha256:708ce26cb2269eeab2c97e749d64c7b7ba82b79b35b829d7ba5ca9dfb58a8a58 ;;
  processor) image=sha256:47338d1fe95a14093c2d7d943cc93024e75dbfa2f73d690b151133fe161d027c ;;
  processor-openssl-fixture) image=sha256:24318fe6742ed27c4633ac717c9bca0e83270de2868d29a2a6b3bb06a68cb36f ;;
  *) exit 2 ;;
esac
podman --remote=false run --rm --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --entrypoint /usr/local/bin/python "$image" -c '
import ctypes
import hashlib
import json
from pathlib import Path
import pymupdf

class Info(ctypes.Structure):
    _fields_ = [("filename", ctypes.c_char_p), ("base", ctypes.c_void_p),
                ("symbol", ctypes.c_char_p), ("address", ctypes.c_void_p)]

dladdr = ctypes.CDLL(None).dladdr
dladdr.argtypes = (ctypes.c_void_p, ctypes.POINTER(Info))
dladdr.restype = ctypes.c_int
paths = {line.split()[-1] for line in Path("/proc/self/maps").read_text().splitlines()
         if "/libmupdf.so" in line}
assert paths, "MuPDF must be loaded"
for path in sorted(paths):
    library = ctypes.CDLL(path)
    observed = {}
    for name in ("zlibVersion", "gzwrite", "gzprintf", "inflateBack9"):
        symbol = getattr(library, name, None)
        if symbol is None:
            continue
        info = Info()
        if dladdr(ctypes.cast(symbol, ctypes.c_void_p), ctypes.byref(info)):
            observed[name] = str(Path(info.filename.decode()).resolve())
        if name == "zlibVersion":
            symbol.argtypes = []
            symbol.restype = ctypes.c_char_p
            observed["runtime_zlib"] = symbol().decode()
    with open(path, "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(json.dumps({"mupdf": pymupdf.VersionFitz, "image_library": path,
                      "library_sha256": digest, "resolved_exported_symbols": observed}))
'
