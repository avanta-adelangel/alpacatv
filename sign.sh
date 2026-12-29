#!/bin/bash
# sign.sh RUN_NUMBER  -> release/AlpacaTV-{arm,arm64}-N.apk, signed on this machine.
# GitHub builds with a throwaway key: the real one (Android only updates an app signed with the same key) never leaves home.
set -euo pipefail
N=${1:?build number}; REPO=avanta-adelangel/alpacatv; cd "$(dirname "$0")"
KEY=${ALPACATV_KEY_DIR:-$HOME/.config/alpacatv}
CERT=f5ca559e0017443f3bf0373c280ed94082ec6b66087a3696f26fbb0481c81858
BT=$(ls -d "${ANDROID_HOME:-$HOME/Library/Android/sdk}"/build-tools/* | sort -V | tail -1)
IN=$(mktemp -d); trap 'rm -rf "$IN"' EXIT; mkdir -p release
read -r ID RESULT BRANCH < <(gh run list -R $REPO -w build -L 100 --json databaseId,number,conclusion,headBranch --jq ".[]|select(.number==$N)|\"\(.databaseId) \(.conclusion) \(.headBranch)\"")
[ "$RESULT $BRANCH" = "success main" ] || { echo "build $N: $RESULT on $BRANCH"; exit 1; }
gh run download "$ID" -R $REPO -D "$IN"
for apk in "$IN"/*/*.apk; do
  out=release/$(basename "$apk")
  "$BT/aapt" dump badging "$apk" | grep -q "^package: name='com.delsaeng.alpacatv' versionCode='[0-9]*$(printf %03d "$N")'" || { echo "$apk: wrong app or build number"; exit 1; }
  "$BT/zipalign" -c -p 4 "$apk"
  "$BT/apksigner" sign --ks "$KEY/alpacatv.keystore" --ks-key-alias alpacatv --ks-pass "file:$KEY/keystore.pass" --out "$out" "$apk"
  rm -f "$out.idsig"
  "$BT/apksigner" verify --print-certs "$out" | grep -q "SHA-256 digest: $CERT" || { rm -f "$out"; echo "$out: wrong signature"; exit 1; }
  echo "signed $out"
done
