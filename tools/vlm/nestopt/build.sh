#!/bin/bash
# Build the nestopt placer libraries (Mac: Apple clang; Linux x86_64 / arm64: zig cc cross, freestanding, no libc symbols).
set -euo pipefail
cd "$(dirname "$0")"
F="-O2 -fPIC -shared -fno-builtin -std=c99"
cc $F -o libno_place.darwin-arm64.dylib no_place.c
zig cc -target x86_64-linux-gnu.2.17 $F -nostdlib -o libno_place.linux-x86_64.so no_place.c
zig cc -target aarch64-linux-gnu.2.17 $F -nostdlib -o libno_place.linux-arm64.so no_place.c
for f in libno_place.*; do echo "$f $(md5 -q "$f") undefined: $(nm -u "$f" 2>/dev/null | tr '\n' ' ')"; done
md5 -q no_place.c
