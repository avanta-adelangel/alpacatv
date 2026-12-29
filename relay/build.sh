#!/bin/bash
# build.sh ABI  (armeabi-v7a or arm64-v8a) -> out/ABI/libalpacaaccess.so, the program for AlpacaTV. Needs Go and ANDROID_NDK.
set -euo pipefail
cd "$(dirname "$0")"
case ${1:?ABI} in
  armeabi-v7a) export GOARCH=arm GOARM=7; CLANG=armv7a-linux-androideabi21-clang;;
  arm64-v8a) export GOARCH=arm64; CLANG=aarch64-linux-android21-clang;;
  *) echo "unknown ABI $1"; exit 1;;
esac
# with the NDK (cgo), so that names are looked up by Android itself
export GOOS=android CGO_ENABLED=1; CC=$(echo "$ANDROID_NDK"/toolchains/llvm/prebuilt/*/bin/$CLANG); export CC
go mod verify
go build -trimpath -ldflags "-s -w" -o "out/$1/libalpacaaccess.so" .
ls -l "out/$1"
