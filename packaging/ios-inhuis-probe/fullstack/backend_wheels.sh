#!/usr/bin/env bash
# Runner-local, disposable CI dependencies only. No application requirement
# is removed or changed, and there is no fallback to another platform.
set -euo pipefail
export LC_ALL=C

mode=${1:?expected build or install}
wheelhouse=${2:?expected wheelhouse path}
venv=${RUNNER_TEMP:?runner temp required}/inhuis-ios-backend-venv
requirements=backend/requirements.txt
test -f "$requirements"
[[ "$mode" == build || "$mode" == install ]]

identity() {
    git rev-parse HEAD
    uname -m
    python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")'
    shasum -a 256 "$requirements"
}
if [[ "$mode" == build ]]; then
    mkdir -p "$wheelhouse"
    python -m pip install --upgrade pip
    # Current upstream releases may omit Intel macOS wheels. Let pip resolve
    # the newest compatible binary distributions within the unchanged backend
    # requirements, instead of attempting unsupported QPDF/LLVM source builds.
    python -m pip wheel --only-binary=pikepdf,numba,llvmlite \
        --wheel-dir "$wheelhouse" -r "$requirements"
    identity > "$wheelhouse/identity.txt"
    (cd "$wheelhouse" && shasum -a 256 ./*.whl > SHA256SUMS)
fi

# Fail closed on missing, foreign, modified or extra wheels. Every shard
# installs the very same complete dependency set, without network resolution.
test -d "$wheelhouse"
identity | cmp - "$wheelhouse/identity.txt"
(cd "$wheelhouse" && shasum -a 256 ./*.whl | cmp - SHA256SUMS)
python -m venv "$venv"
"$venv/bin/python" -m pip install --no-index --only-binary=:all: \
    --find-links "$wheelhouse" -r "$requirements"
"$venv/bin/python" -m pip check
"$venv/bin/python" - <<'PY'
import io
import pikepdf
import numba
import llvmlite

# Exercise the actual native libraries, not just their package metadata.
pdf = pikepdf.Pdf.new()
pdf.add_blank_page()
stream = io.BytesIO()
pdf.save(stream)
stream.seek(0)
with pikepdf.Pdf.open(stream) as reopened:
    assert len(reopened.pages) == 1
assert numba.njit(lambda value: value + 1)(1) == 2
print("INHUIS_IOS_BACKEND_WHEELS_GREEN",
      pikepdf.__version__, numba.__version__, llvmlite.__version__)
PY
printf '%s\n' "$venv/bin" >> "${GITHUB_PATH:?GitHub Actions path required}"
