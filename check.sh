#!/bin/sh
# Usage: sh check.sh File.lean [More.lean ...]
# Runs Lean on each file and prints the verdict.
[ $# -gt 0 ] || { echo "usage: sh check.sh File.lean [More.lean ...]"; exit 2; }
for f in "$@"; do
  out="$(lean "$f" 2>&1)"
  status=$?
  [ -n "$out" ] && printf '%s\n' "$out"
  if [ $status -ne 0 ]; then
    echo "REJECTED    $f"
  elif printf '%s' "$out" | grep -q "declaration uses 'sorry'"; then
    echo "NOT PROVED  $f  (it still contains sorry)"
  else
    echo "ACCEPTED    $f"
  fi
done
