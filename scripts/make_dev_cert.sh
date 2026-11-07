#!/usr/bin/env bash
# One-time, per-Mac: creates a self-signed "Oculiz Dev" code-signing
# certificate in your login keychain so local builds get a STABLE signing
# identity.
#
# Why this matters: an ad-hoc-signed app's identity is the hash of its exact
# binary (`codesign -d -r-` shows `cdhash H"..."`). macOS's privacy database
# (TCC) keys Screen Recording / Microphone grants on that identity, so every
# rebuild looks like a new app and the "Oculiz would like to record this
# computer's screen" prompt comes back no matter what you granted. A
# certificate-based identity (`certificate leaf = H"..."`) is the same across
# rebuilds, so a grant sticks. build_mac.sh picks this identity up
# automatically when it exists.
#
# This is NOT an Apple Developer ID: Gatekeeper still needs right-click →
# Open on other Macs, exactly as before. It only fixes permission persistence.
#
# Expect one or two macOS dialogs: your password to trust the certificate,
# and (on first build) "codesign wants to use key ..." → click Always Allow.
set -euo pipefail

NAME="${1:-Oculiz Dev}"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

# Lets codesign use the private key without a keychain prompt on every call.
# Without this, builds fail intermittently with errSecInternalComponent —
# each of the several codesign invocations per bundle pops a dialog, and any
# one that isn't clicked in time fails the whole build. Asks for your login
# password (that's the keychain password, and it isn't stored anywhere).
allow_codesign() {
    echo
    echo "Allowing codesign to use the \"$NAME\" key without prompting"
    echo "(enter your Mac login password when asked):"
    security set-key-partition-list -S apple-tool:,apple:,codesign: -s -D "$NAME" "$KEYCHAIN" >/dev/null
}

if security find-identity -v -p codesigning 2>/dev/null | grep -q "\"$NAME\""; then
    echo "An identity named \"$NAME\" already exists:"
    security find-identity -v -p codesigning | grep "\"$NAME\""
    allow_codesign
    exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 3650 \
    -keyout "$work/key.pem" -out "$work/cert.pem" -subj "/CN=$NAME" \
    -addext "keyUsage=critical,digitalSignature" \
    -addext "extendedKeyUsage=critical,codeSigning" \
    -addext "basicConstraints=critical,CA:false" 2>/dev/null

# LibreSSL (macOS default) writes a legacy PKCS#12 that `security import`
# accepts; OpenSSL 3 needs -legacy for the same result.
if openssl version | grep -q '^OpenSSL 3'; then legacy="-legacy"; else legacy=""; fi
openssl pkcs12 -export $legacy -inkey "$work/key.pem" -in "$work/cert.pem" \
    -out "$work/dev.p12" -passout pass:x -name "$NAME"

# -T lets codesign use the private key without a per-build prompt.
security import "$work/dev.p12" -k "$KEYCHAIN" -P x \
    -T /usr/bin/codesign -T /usr/bin/security >/dev/null

# Self-signed certs aren't trusted for code signing until you say so —
# this is the step that asks for your password (user trust domain only,
# no sudo).
security add-trusted-cert -r trustRoot -p codeSign -k "$KEYCHAIN" "$work/cert.pem"

allow_codesign

echo
echo "Created and trusted:"
security find-identity -v -p codesigning | grep "\"$NAME\"" || {
    echo "  (identity not yet listed as valid — if you cancelled the trust dialog, re-run this script)"; exit 1; }
echo
echo "Next: ./build_mac.sh   (it will sign with \"$NAME\" automatically)"
echo "Then, once, clear the stale ad-hoc grant so the new identity starts clean:"
echo "  tccutil reset ScreenCapture com.oculiz.desktop"
echo "  tccutil reset Microphone   com.oculiz.desktop"
