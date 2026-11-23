#!/bin/sh
set -eu

echo "Decrypting .sops.env..."
sops -d .sops.env > .env
echo "Decryption complete. Removing SOPS file"
# Don't remove .sops.env
# It makes Arcane unable to redeploy a project without pulling it first, even when nothing has changed.
