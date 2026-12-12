#!/usr/bin/env python3
"""cut_energy.py — find safe cut points by measuring voice-band loudness.

  python3 cut_energy.py raw/talk.mp4 9.45 29.75 42.05

For each time given, prints the loudness (dB) of the 300–3000 Hz band in 50 ms steps,
0.4 s either side. Cut inside a dip (the gap between words), never on a peak.
Works when the clip has a music bed, where ffmpeg's silencedetect finds nothing.
"""
import subprocess, sys
import numpy as np

src, times = sys.argv[1], [float(t) for t in sys.argv[2:]]
raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", src, "-af", "highpass=f=300,lowpass=f=3000",
                      "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
x = np.frombuffer(raw, np.int16).astype(float)
if len(x) == 0:
    sys.exit(f"{src}: no audio track — this tool measures the voice band, so it cannot help; "
             "pick cuts from the contact sheet instead.")
w = 800  # 50 ms at 16 kHz
e = np.array([20 * np.log10(np.sqrt(np.mean(x[i:i + w] ** 2)) + 1) for i in range(0, len(x) - w, w)])
if float(np.max(np.abs(x))) < 1:          # all zero: no sound, so any "dip" printed would be fake
    sys.exit(f"{src}: silent — dips in this file mean nothing; pick cuts from the contact sheet instead.")
for t in times:
    i = int(t / 0.05)
    win = range(max(i - 8, 0), min(i + 9, len(e)))
    low = min(win, key=lambda k: e[k])
    print(f"{t:7.2f}s  " + " ".join(f"{k * 0.05:.2f}:{e[k]:.0f}" for k in win) + f"   quietest {low * 0.05:.2f}s")
