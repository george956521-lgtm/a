#!/usr/bin/env bash
# Dependency-free fallback for environments without Python 3 or Node.js.

set +e

TIMEOUT="${AUDIT_TIMEOUT:-20}"
OUT_DIR="${AUDIT_OUT_DIR:-/app/frontend}"
READFLAG="${AUDIT_READFLAG:-/readflag}"

coproc AUDIT_PROC { "$READFLAG" 2>&1; }
pid=$AUDIT_PROC_PID
exec {outfd}<&"${AUDIT_PROC[0]}"
exec {infd}>&"${AUDIT_PROC[1]}"

buffer=""
sent=0
eof=0
start=$SECONDS

while :; do
  chunk=""
  while :; do
    IFS= read -r -N 1 -t 0.15 ch <&$outfd
    rc=$?
    if (( rc == 0 )); then
      chunk+="$ch"
    elif (( rc > 128 )); then
      break
    else
      eof=1
      break
    fi
  done

  if [[ -n "$chunk" ]]; then
    buffer+="$chunk"
  fi

  if (( ! sent )); then
    normalized="$buffer"
    normalized="${normalized//×/*}"
    normalized="${normalized//÷//}"
    normalized="${normalized//−/-}"
    expr=""
    rest="$normalized"
    re='[-+]?[0-9]+(\.[0-9]+)?([[:space:]]*[+\-*/%][[:space:]]*[-+]?[0-9]+(\.[0-9]+)?)+'
    while [[ $rest =~ $re ]]; do
      expr="${BASH_REMATCH[0]}"
      rest="${rest#*"$expr"}"
      [[ -z "$expr" ]] && break
    done
    if [[ -n "$expr" ]]; then
      ans=""
      if command -v awk >/dev/null 2>&1; then
        ans=$(awk "BEGIN { printf \"%.15g\", ($expr) }" 2>/dev/null)
      else
        ans=$(( expr ))
      fi
      if [[ -n "$ans" ]]; then
        printf '%s\n' "$ans" >&$infd 2>/dev/null
        exec {infd}>&-
        sent=1
      fi
    fi
  fi

  if (( eof )); then
    break
  fi

  if ! kill -0 "$pid" 2>/dev/null; then
    while :; do
      IFS= read -r -N 1 -t 0.15 ch <&$outfd
      rc=$?
      if (( rc == 0 )); then
        buffer+="$ch"
      elif (( rc > 128 )); then
        break
      else
        break
      fi
    done
    break
  fi

  if (( SECONDS - start > TIMEOUT )); then
    kill "$pid" 2>/dev/null
    break
  fi
done

raw="$buffer"
if command -v sed >/dev/null 2>&1; then
  raw=$(printf '%s' "$raw" | sed -r $'s/\x1B\\[[0-9;?]*[ -/]*[@-~]//g')
fi

flag=""
rest="$raw"
while [[ $rest =~ [A-Za-z][A-Za-z0-9_]*[{][^}]*[}] ]]; do
  flag="${BASH_REMATCH[0]}"
  rest="${rest#*"$flag"}"
done
if [[ -z "$flag" ]]; then
  flag="$raw"
fi

result="$flag"
if [[ -z "$result" ]]; then
  result="$raw"
fi
if mkdir -p "$OUT_DIR" 2>/dev/null; then
  if [[ -n "$result" ]]; then
    printf '%s\n' "$result" > "$OUT_DIR/flag.txt" 2>/dev/null
  fi
  if [[ -n "$raw" ]]; then
    printf '%s\n' "$raw" > "$OUT_DIR/audit_output.txt" 2>/dev/null
  fi
fi

if [[ -n "$raw" ]]; then
  printf '%s' "$raw"
  if [[ "$raw" != *$'\n' ]]; then
    printf '\n'
  fi
fi
if [[ -n "$flag" ]]; then
  if [[ "$raw" != *"$flag"* ]]; then
    printf '%s\n' "$flag"
  fi
  printf 'FLAG=%s\n' "$flag"
fi
