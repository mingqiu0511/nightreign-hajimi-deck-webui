#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="$SCRIPT_DIR/lsteamclient_shim.c"
OUTPUT="${1:-$SCRIPT_DIR/lsteamclient_shim.dll}"

if [[ ! -f "$SOURCE" ]]; then
    echo "ERROR: missing source $SOURCE" >&2
    exit 1
fi

compiler=""
if command -v zig >/dev/null 2>&1; then
    compiler=zig
    echo "Using zig cc for x86_64 Windows DLL"
    zig cc -target x86_64-windows-gnu -shared -fuse-ld=lld -Os \
        -o "$OUTPUT" "$SOURCE"
elif command -v x86_64-w64-mingw32-gcc >/dev/null 2>&1; then
    compiler=x86_64-w64-mingw32-gcc
    echo "Using x86_64-w64-mingw32-gcc for Windows DLL"
    x86_64-w64-mingw32-gcc -shared -Os -o "$OUTPUT" "$SOURCE"
else
    echo "UNCOMPILED: zig and x86_64-w64-mingw32-gcc were not found."
    echo "Install zig or the mingw-w64 x86_64 cross compiler, then rerun this script."
    echo "The C source is self-contained and has no project-specific include files."
    exit 0
fi

[[ -s "$OUTPUT" ]] || { echo "ERROR: compiler produced no DLL" >&2; exit 1; }

# Verify the PE export directory without requiring llvm-readobj or objdump.
# Forwarded exports are listed in the PE export name table even though their
# target is another DLL.
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    PYTHON_BIN=python
fi
"$PYTHON_BIN" - "$OUTPUT" <<'PY'
import struct
import sys

path = sys.argv[1]
blob = open(path, "rb").read()
if blob[:2] != b"MZ":
    raise SystemExit("ERROR: output is not a PE DLL")
pe = struct.unpack_from("<I", blob, 0x3C)[0]
if blob[pe:pe + 4] != b"PE\0\0":
    raise SystemExit("ERROR: invalid PE signature")
coff = pe + 4
sections = struct.unpack_from("<H", blob, coff + 2)[0]
optional_size = struct.unpack_from("<H", blob, coff + 16)[0]
optional = coff + 20
magic = struct.unpack_from("<H", blob, optional)[0]
directory = optional + (112 if magic == 0x20B else 96)
export_rva, _ = struct.unpack_from("<II", blob, directory)
if not export_rva:
    raise SystemExit("ERROR: DLL has no export directory")
section_table = optional + optional_size
def rva_to_file(rva):
    for index in range(sections):
        row = section_table + index * 40
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from("<IIII", blob, row + 8)
        span = max(virtual_size, raw_size)
        if virtual_address <= rva < virtual_address + span:
            return raw_pointer + (rva - virtual_address)
    raise SystemExit(f"ERROR: cannot map export RVA 0x{rva:x}")

export = rva_to_file(export_rva)
number_of_names = struct.unpack_from("<I", blob, export + 24)[0]
names_rva = struct.unpack_from("<I", blob, export + 32)[0]
names = []
names_file = rva_to_file(names_rva)
for index in range(number_of_names):
    name_rva = struct.unpack_from("<I", blob, names_file + index * 4)[0]
    start = rva_to_file(name_rva)
    end = blob.index(b"\0", start)
    names.append(blob[start:end].decode("ascii", "replace"))
required = "Steam_TerminateGameConnection"
if required not in names:
    raise SystemExit(f"ERROR: missing export {required}")
print(f"VERIFIED: {required} exported by {path}")
PY

echo "COMPILED: $compiler -> $OUTPUT"
