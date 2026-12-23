#!/usr/bin/env bash
# Build and install libsecp256k1 0.3.2, the version cardano-node 11.2.4 links.
#
# cardano-node 11.2.4's flake.lock pins iohk-nix cea7b9b1, whose
# overlays/crypto/libsecp256k1.nix builds bitcoin-core/secp256k1 tag v0.3.2
# (commit acf5c55ae6a94e5ca847e07def40427547876101) with
# "--enable-benchmark=no --enable-module-recovery". The extrakeys and
# schnorrsig modules the Plutus builtins need are on by default in 0.3.x.
#
# PREFIX (default /usr/local) sets the install prefix. If the library does not
# land on the default search path, point PYSECP_SO at it, e.g.
#   export PYSECP_SO="$PREFIX/lib/libsecp256k1.so"     # Linux
#   export PYSECP_SO="$PREFIX/lib/libsecp256k1.dylib"  # macOS
set -euo pipefail

SECP256K1_TAG="v0.3.2"
SECP256K1_REV="acf5c55ae6a94e5ca847e07def40427547876101"
PREFIX="${PREFIX:-/usr/local}"

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT

git clone https://github.com/bitcoin-core/secp256k1 "$workdir/secp256k1"
cd "$workdir/secp256k1"
git checkout "$SECP256K1_REV"
test "$(git describe --tags --exact-match)" = "$SECP256K1_TAG"

./autogen.sh
./configure --prefix="$PREFIX" --enable-benchmark=no --enable-module-recovery
make
make check

if [ -w "$PREFIX" ]; then
  make install
else
  echo "Installing to $PREFIX, please enter sudo credentials if necessary"
  sudo make install
fi
