#!/usr/bin/env bash
# The send-mode action's logic (action.yml passes its inputs as these environment variables). Testable on its own:
# tests/test_send_mode.py runs it with different events and inputs.
#
#   automatic run (EVENT in AUTOMATIC_EVENTS, or SCHEDULED "true": a dispatch from the newsletter-cron Worker
#   standing in for GitHub's schedule): SEND_ARGS if SEND_ENABLED is "true", else DRAFT_ARGS; then SCHEDULED_ARGS
#   example dispatch (EXAMPLE "true"):          EXAMPLE_ARGS --preview-to "$PREVIEW_TO" (PREVIEW_TO required unless
#                                               PREVIEW_REQUIRED is "false"; then it's left off with a notice)
#   any other run:                              --mode "${MODE:-$DEFAULT_MODE}", plus MANUAL_SEND_ARGS for a manual send
# SKIP_IF_UNCONFIGURED "true": no BUTTONDOWN_API_KEY and SEND_ENABLED not "true" (and not an example) skips quietly.
# SKIP_DRY_RUN "true": a dry-run dispatch skips the command.
# Then RUN runs with the arguments as "$@" (appended at the end unless RUN uses "$@" itself). Exit HELD_EXIT means a
# held send (the draft is saved, nothing sent): ON_HELD "fail" (default) fails this step with it; "continue" records
# held=true, passes, and leaves failing the run to a later step. Without RUN, the arguments go to ARGS_FILE
# (NUL-separated; read them with  mapfile -d '' ARGS < "$ARGS_FILE").
# A value of "none" stands for an empty argument list (e.g. DRAFT_ARGS=none for a CLI that drafts by default).
set -euo pipefail

: "${EVENT:?}" "${EXAMPLE:=}" "${MODE:=}" "${SEND_ENABLED:=}" "${PREVIEW_TO:=}" "${BUTTONDOWN_API_KEY:=}"
: "${SCHEDULED:=}" "${AUTOMATIC_EVENTS:=schedule workflow_run}" "${DEFAULT_MODE:=dry-run}"
: "${SEND_ARGS:=--mode send}" "${DRAFT_ARGS:=--mode draft}" "${EXAMPLE_ARGS:=--mode draft --example}"
: "${SCHEDULED_ARGS:=}" "${MANUAL_SEND_ARGS:=}" "${PREVIEW_REQUIRED:=true}" "${SKIP_DRY_RUN:=false}"
: "${SKIP_IF_UNCONFIGURED:=false}" "${RUN:=}" "${HELD_EXIT:=3}" "${ON_HELD:=fail}"
: "${GITHUB_OUTPUT:=/dev/null}" "${ARGS_FILE:=${RUNNER_TEMP:-/tmp}/send-mode-args}"

words() { [ "$1" = "none" ] && return 0; read -ra W <<< "$1" || true; ARGS+=(${W[@]+"${W[@]}"}); }
out() { echo "$1=$2" >> "$GITHUB_OUTPUT"; }
skip() { echo "$1"; out mode skip; out skip true; out held false; exit 0; }

ARGS=()
automatic=false
for e in $AUTOMATIC_EVENTS; do [ "$EVENT" = "$e" ] && automatic=true; done
[ "$SCHEDULED" = "true" ] && automatic=true

if [ "$SKIP_IF_UNCONFIGURED" = "true" ] && [ "$EXAMPLE" != "true" ] && [ -z "$BUTTONDOWN_API_KEY" ] && [ "$SEND_ENABLED" != "true" ]; then
  skip "No BUTTONDOWN_API_KEY secret and SEND_ENABLED is not true: this topic's email is not set up yet; skipping it."
fi

if [ "$automatic" = "true" ]; then
  if [ "$SEND_ENABLED" = "true" ]; then mode=send; words "$SEND_ARGS"; else
    mode=draft; echo "Not sending: SEND_ENABLED is not true, so this run saves a checked draft."; words "$DRAFT_ARGS"; fi
  words "$SCHEDULED_ARGS"
elif [ "$EXAMPLE" = "true" ]; then
  mode=example
  words "$EXAMPLE_ARGS"
  if [ -n "$PREVIEW_TO" ]; then ARGS+=(--preview-to "$PREVIEW_TO")
  elif [ "$PREVIEW_REQUIRED" = "true" ]; then echo "::error::PREVIEW_TO secret not set"; exit 1
  else echo "PREVIEW_TO is not set: the example draft gets no test copy."; fi
else
  mode="${MODE:-$DEFAULT_MODE}"
  if [ "$mode" = "dry-run" ] && [ "$SKIP_DRY_RUN" = "true" ]; then skip "dry run: nothing sent"; fi
  ARGS+=(--mode "$mode")
  [ "$mode" = "send" ] && words "$MANUAL_SEND_ARGS"
fi

out mode "$mode"; out skip false
echo "send-mode: $mode (event $EVENT$([ "$SCHEDULED" = "true" ] && echo ', acting as the scheduled run'))"

if [ -z "$RUN" ]; then
  printf '%s\0' ${ARGS[@]+"${ARGS[@]}"} > "$ARGS_FILE"
  out args_file "$ARGS_FILE"; out held false
  exit 0
fi
case "$RUN" in *'$@'*) cmd="$RUN" ;; *) cmd="$RUN \"\$@\"" ;; esac
rc=0
bash -o pipefail -c "$cmd" send-mode ${ARGS[@]+"${ARGS[@]}"} || rc=$?
if [ "$rc" = "$HELD_EXIT" ]; then
  out held true
  echo "::error::HELD: the send was saved as a Buttondown draft, not sent (exit $HELD_EXIT); the reason is above."
  if [ "$ON_HELD" = "continue" ]; then exit 0; fi
  exit "$rc"
fi
out held false
exit "$rc"
