#!/usr/bin/env bash
# contact_sheet.sh — one image of timestamped thumbnails, so Claude can "see" a clip.
#   scripts/contact_sheet.sh raw/clip.mp4 [seconds_between_frames=5] [rows=8]
set -euo pipefail
in="$1"; step="${2:-5}"; rows="${3:-8}"
out="work/sheet_$(basename "${in%.*}").jpg"
mkdir -p work
ffmpeg -loglevel error -y -i "$in" \
  -vf "fps=1/${step},scale=320:-1,drawtext=text='%{pts\:hms}':x=6:y=6:fontsize=20:fontcolor=yellow:box=1:boxcolor=black@0.6,tile=6x${rows}" \
  -frames:v 1 "$out"
echo "$out"
