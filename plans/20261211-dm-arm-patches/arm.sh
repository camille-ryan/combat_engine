#!/bin/bash
# One arm of plans/20261210-dm-arms.md. $1 is the arm's name.
#
# Every abort condition from the plan is here rather than in a human's head,
# because the plan says nobody is watching:
#   * the model must answer before EVERY seed -- a dead model does not fail a
#     run, it flatters it, because --no-llm's canned "The moment passes."
#     scores as a very clean DM;
#   * a silent tail voids the seed -- a bank that runs dry makes beats.py
#     SKIP rewrote_player rather than score it zero;
#   * one process per seed, snapshot between, because the scorers read the
#     last record per scene and pooling two runs is not a measurement.
set -u
ARM="$1"
OUT="plans/out"
MOD="modules/thunderspire/module.json"
LINES="modules/thunderspire/lines.txt"
mkdir -p "$OUT"

for s in 11 23 37; do
  TAG="$ARM-$s"
  if ! curl -s -m 10 -o /dev/null localhost:11434/api/tags; then
    echo "ABORT $TAG: nothing serving at 11434" | tee -a "$OUT/$ARM.status"
    exit 1
  fi
  # **Start each seed on an EMPTY log.** `logs/<module>.campaign.jsonl`
  # appends, and beats.py scores every record in the file -- the first
  # baseline attempt scored 152 beats instead of this run's ~36, because
  # the file still held every earlier playthrough. A seed measured against
  # another run's beats is not a seed.
  rm -f logs/thunderspire.campaign.jsonl "logs/$TAG.prompts.jsonl"
  echo "=== $TAG begin $(date +%H:%M:%S)" | tee -a "$OUT/$ARM.status"
  # **CE_CAPTURE on, from here on.** The first three arms ran without it
  # and `beats.py` said so twelve times; three diagnoses were written off
  # replies alone and three of the last four were wrong. #1807.
  CE_CAPTURE="logs/$TAG.prompts.jsonl" \
  uv run scripts/play.py --play "$MOD" --seed "$s" --solo --god-mode \
      --save "$TAG" --lines "$LINES" > "$OUT/$TAG.log" 2>&1
  PLAY=$?
  if [ $PLAY -ne 0 ]; then
    echo "ABORT $TAG: play.py exit $PLAY" | tee -a "$OUT/$ARM.status"
    exit 1
  fi
  # **Require LEFTOVERS, do not look for the warning.** play.py prints
  # "every scripted line was used -- IF the run had more beats than lines,
  # the tail had a silent player" whenever the bank is exactly consumed:
  # a conditional caveat, not a finding. The first version of this check
  # treated it as a failure and aborted a seed that was fine -- the bank
  # was 36 against 36 beats, correct to the line and with no headroom.
  # The unambiguous signal is the other branch, and play.py's own comment
  # says so: "Leftovers are harmless and are printed too, so the two cases
  # are told apart rather than inferred."
  if ! grep -q "scripted line(s) unused" "$OUT/$TAG.log"; then
    echo "ABORT $TAG: no leftover lines, so a silent tail cannot be ruled out" \
        | tee -a "$OUT/$ARM.status"
    exit 1
  fi
  cp logs/thunderspire.campaign.jsonl "logs/$TAG.campaign.jsonl"
  uv run scripts/beats.py --log "logs/$TAG.campaign.jsonl" --module "$MOD" \
      --save "saves/$TAG.json" --covered --json "$OUT/$TAG.json" \
      --prompts "logs/$TAG.prompts.jsonl" \
      > "$OUT/$TAG.beats" 2>&1
  echo "=== $TAG done  $(date +%H:%M:%S)  beats exit $?" \
      | tee -a "$OUT/$ARM.status"
done
echo "=== $ARM COMPLETE $(date +%H:%M:%S)" | tee -a "$OUT/$ARM.status"
