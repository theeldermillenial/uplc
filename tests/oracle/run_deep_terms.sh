#!/bin/sh
# Evaluate the deep-term programs with the plutus 1.71.0.0 uplc.
#
#   python tests/oracle/record_deep_terms.py write <dir>
#   docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run_deep_terms.sh /w
#   python tests/oracle/record_deep_terms.py record <dir>
#
# (copy this script into <dir> first). The image is the oracle sidecar's
# (vibe-node infra/plutus-oracle), which ships uplc 1.71.0.0.
set -u
d=${1:-/w}
cd "$d" || exit 1
for f in *.flat; do
  case "$f" in *.result.flat) continue ;; esac
  c=${f%.flat}
  [ -f "$c.rc" ] && continue
  uplc evaluate -c -i "$f" >"$c.out" 2>"$c.err"
  echo $? >"$c.rc"
  if [ "$(cat "$c.rc")" = 0 ]; then
    # The result term without the budget lines, as a program, re-encoded to flat.
    { printf '(program 1.1.0 '; sed '/^CPU budget:/,$d' "$c.out"; printf ')\n'; } >"$c.result.uplc"
    uplc convert -i "$c.result.uplc" --if textual --of flat -o "$c.result.flat"
  fi
done
# Restricting mode: "<case> <cpu> <mem>" per line in restricting.txt.
if [ -f restricting.txt ]; then
  while read -r c cpu mem; do
    uplc evaluate -R "$cpu:$mem" -i "$c.flat" >"$c.R.out" 2>"$c.R.err"
    echo $? >"$c.R.rc"
  done <restricting.txt
fi
