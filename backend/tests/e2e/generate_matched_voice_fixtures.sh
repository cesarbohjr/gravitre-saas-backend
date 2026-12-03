#!/usr/bin/env bash
# Deterministic synthetic *speech input*. Recognition and reply synthesis
# are still performed by the live providers in the matched browser test.
set -euo pipefail
dest="${1:?fixture output directory required}"
mkdir -p "$dest"
ffmpeg -nostdin -hide_banner -loglevel error -y -f lavfi \
  -i "flite=text='Please review the current account priorities':voice=slt" \
  -af apad=pad_dur=0.7 -ar 16000 -ac 1 -c:a pcm_s16le "$dest/old.wav"
ffmpeg -nostdin -hide_banner -loglevel error -y -f lavfi \
  -i "flite=text='Please give me the recovery status':voice=slt" \
  -af apad=pad_dur=0.7 -ar 16000 -ac 1 -c:a pcm_s16le "$dest/next.wav"
