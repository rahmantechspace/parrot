#!/bin/sh
# Make a local code-signing certificate ("Parrot Developer") so every build has the SAME identity.
#
# Why: an ad-hoc signed app (codesign -) is identified by the hash of its binary, so macOS forgets every
# permission (Accessibility, Screen Recording, Microphone) each time Parrot is rebuilt. Signing with one
# certificate gives Parrot a stable identity: permissions survive rebuilds and version updates, here and on
# the Macs the build is installed on. It does NOT replace Apple's Developer ID: Gatekeeper still shows the
# "unverified developer" step once, exactly as for an ad-hoc build.
#
# Run once:  sh scripts/macos_signing_cert.sh     (macOS asks for your login password once, to trust the cert)
# build.py then picks the identity up by itself when APPLE_SIGN_IDENTITY is not set.
set -e
NAME="${1:-Parrot Developer}"
if security find-identity -v -p codesigning 2>/dev/null | grep -q "\"$NAME\""; then
    echo "identity \"$NAME\" already exists"; exit 0
fi
T=$(mktemp -d)
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -keyout "$T/key.pem" -out "$T/cert.pem" \
    -subj "/CN=$NAME" -addext "keyUsage=critical,digitalSignature" -addext "extendedKeyUsage=critical,codeSigning" \
    -addext "basicConstraints=critical,CA:FALSE" >/dev/null 2>&1
openssl pkcs12 -export -legacy -out "$T/id.p12" -inkey "$T/key.pem" -in "$T/cert.pem" -passout pass:parrot -name "$NAME" 2>/dev/null || \
    openssl pkcs12 -export -macalg sha1 -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -out "$T/id.p12" -inkey "$T/key.pem" -in "$T/cert.pem" -passout pass:parrot -name "$NAME"
KC="$HOME/Library/Keychains/login.keychain-db"
security import "$T/id.p12" -k "$KC" -P parrot -T /usr/bin/codesign -T /usr/bin/security >/dev/null
security add-trusted-cert -r trustRoot -p codeSign -k "$KC" "$T/cert.pem"
rm -rf "$T"
security find-identity -v -p codesigning | grep "\"$NAME\"" && echo "identity \"$NAME\" ready"
