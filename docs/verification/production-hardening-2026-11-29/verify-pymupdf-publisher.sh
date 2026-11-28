#!/usr/bin/env bash
set -euo pipefail
umask 077

root=/home/venuvikaas/civictrace-production-hardening-20261122
work=$(mktemp -d "$root/pymupdf-publisher-XXXXXXXX")
printf 'Evidence directory %s\n' "$work"
cd "$work"

filename=pymupdf-2.2-cp311-abi3-manylinux_2_28_x86_64.whl
older="$root/api-minimal-consolidated-ekFbBp6l/context/wheels/pymupdf-2.1-cp311-abi3-manylinux_2_28_x86_64.whl"
verifier=pypi_attestations-0.0.32-py3-none-any.whl

download() {
    curl --fail --silent --show-error --location --proto '=https' \
        --connect-timeout 10 --max-time 180 --output "$2" "$1"
}
download "https://files.pythonhosted.org/packages/f8/93/39572a59bf30eab2d4b1d9e998fb6e446427580559ce8d7c2fc3ab1a7efb/$verifier" "$verifier"
printf '%s  %s\n' ec7bc5919783964a2b4605fc10e2167a2031daa1efbc04bfadc4a653cda480e6 "$verifier" | sha256sum --check
download "https://files.pythonhosted.org/packages/6e/08/86eee736b37e75bea39286205eb2a8e1c5defad63de7ec86bb6cd8b02a86/$filename" "$filename"
printf '%s  %s\n' 62f4e616192d86419f94ce59c9de498e5f735c682908488c1305f4acec8b0dc0 "$filename" | sha256sum --check
printf '%s  %s\n' a9efa2e9e5f469d3b5749199329739cfef1ff1d1846538ced4885c544eecbcd9 "$older" | sha256sum --check --status

download "https://pypi.org/integrity/pymupdf/2.2/$filename/provenance" "$filename.provenance"
python3 -m venv .venv
.venv/bin/python -m pip --isolated --disable-pip-version-check install -q \
    --index-url https://pypi.org/simple --only-binary=:all: "./$verifier"
.venv/bin/pypi-attestations verify pypi \
    --repository https://github.com/ArtifexSoftware/aptest \
    --provenance-file "$filename.provenance" "$filename" 2>&1 | tee publisher-verification.log
test -s publisher-verification.log
if .venv/bin/pypi-attestations verify pypi \
    --repository https://github.com/pymupdf/PyMuPDF \
    --provenance-file "$filename.provenance" "$filename" > wrong-publisher.log 2>&1; then
    printf 'Wrong publisher was accepted.\n' >&2
    exit 3
else
    wrong_publisher_status=$?
fi
grep -F 'provenance was signed by repository "ArtifexSoftware/aptest", expected "pymupdf/PyMuPDF"' wrong-publisher.log
{
    printf 'Verifier '
    .venv/bin/python -c 'from importlib.metadata import version; print(version("pypi-attestations"))'
    printf 'Publisher https://github.com/ArtifexSoftware/aptest\n'
    printf 'Workflow https://github.com/ArtifexSoftware/aptest/actions/runs/45720189724\n'
    printf 'Publishing commit 7b9f617c19fb47634fb26a468f2f129ecaa392a2\n'
    printf 'Publisher verification exit status 0\n'
    printf 'Wrong-publisher verification exit status %s\n' "$wrong_publisher_status"
} | tee publisher-evidence.txt

python3 - "$older" "$filename" <<'PY' | tee native-library-hashes.json
import hashlib
import json
import sys
from pathlib import PurePosixPath
from zipfile import ZipFile

inventories = {}
for wheel in sys.argv[1:]:
    native = {}
    with ZipFile(wheel) as package:
        for name in sorted(package.namelist()):
            if ".so" in PurePosixPath(name).name:
                with package.open(name) as member:
                    native[name] = hashlib.file_digest(member, "sha256").hexdigest()
    assert any("/libmupdf.so" in name for name in native), "MuPDF library absent"
    inventories[PurePosixPath(wheel).name] = native
print(json.dumps(inventories, indent=2))
PY
