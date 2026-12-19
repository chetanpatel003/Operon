#!/usr/bin/env bash
# Prints the code-signing identity macOS builds should use, or "-" (ad-hoc)
# when this Mac has none. Sourced by build_mac.sh and Oculiz_MacOS/build_mac.sh.
#
# Order: $APPLE_SIGNING_IDENTITY if set, then the self-signed identities
# scripts/make_dev_cert.sh creates ("Oculiz Dev", or "Operon Dev" from before
# the rename). A stable identity keeps the app (and its backend, which is what
# reads the keychain) the same program across rebuilds, so macOS remembers
# "Always Allow" for the keychain and the Screen Recording / Microphone grants.
# Ad-hoc signing makes every rebuild a new program: the prompts come back.
mac_signing_identity() {
    # A build to hand to someone else (OCULIZ_FOR_SHARING=1): ad-hoc. The "Oculiz Dev" certificate is self-made and only
    # this Mac trusts it; on another Mac a signature from an unknown certificate can stop the app from opening at all
    # ("The application can't be opened"), where an ad-hoc one gets the normal right-click, Open path.
    if [ "${OCULIZ_FOR_SHARING:-0}" = "1" ]; then
        printf '%s\n' "-"
        return
    fi
    if [ -n "${APPLE_SIGNING_IDENTITY:-}" ]; then
        printf '%s\n' "$APPLE_SIGNING_IDENTITY"
        return
    fi
    local ids name
    ids="$(security find-identity -v -p codesigning 2>/dev/null || true)"
    for name in "Oculiz Dev" "Operon Dev"; do
        if printf '%s\n' "$ids" | grep -q "\"$name\""; then
            printf '%s\n' "$name"
            return
        fi
    done
    printf '%s\n' "-"
}
