#!/usr/bin/env python3
"""make_short.py — turn a JSON edit spec into a finished 9:16 short in ONE encode.

  python3 make_short.py spec.json [--preview 4.5,20,40]   # preview = frames only, no render

Spec (all times in seconds):
{
  "output": "out.mp4",
  "media_dir": "raw",                              # footage folder; temp files go to "work_dir" (default work/)
  "segments": [                                   # in order; fade = dissolve INTO the next segment
    {"file": "launch.mp4", "in": 36.0, "out": 43.4, "kind": "silent", "fade": 0.5},
    {"file": "talk.mp4",   "in": 2.1,  "out": 9.45, "kind": "box",    "fade": 0.3, "transition": "fade"},
    {"kind": "card", "dur": 4.0}                  # closing card (text comes from titles)
  ],
  # kind: box = 16:9 centred on a blurred copy (keeps its audio) | silent = box, muted
  #       rotate = crop [crop] then turn 90° clockwise — only for footage that lies sideways even in a player
  #                (side-mounted cameras); phone rotation metadata is applied automatically, do not use rotate for it
  #       crop = crop [w,h,x,y] (one panel of a picture-in-picture layout), fit width, top at fg_top
  #       card = dark end card
  # "layout": {"sub_zh_top": 1300, "sub_en_bottom": 300}   # move subtitles clear of a tall picture
  # Footage: any format. Phone files (HDR, 10-bit, VFR, rotation, no audio) are fixed automatically
  # by prep_media.py before cutting; crop coordinates are measured on the picture as a player shows it.
  # Same-source continuation across a layout change: next "in" = previous "out" - fade, so the overlap is identical audio
  "subs":   [{"seg": 1, "in": 2.57, "out": 3.97, "zh": "中文", "en": "English"}],   # source-clip times
  "titles": [{"style": "TITLE", "at": "S0+0.9", "until": "E0", "text": "第一行\\N第二行", "mv": 370}],
  # at/until: "S<i>+x" start of segment i, "E<i>-x" end of segment i, "END-x" end of video
  "music":  {"loud_until": "S2", "loud_from": "S6", "bed": 0.3}      # where the music sits low
}
"""
import json, os, re, subprocess, sys, wave
import numpy as np

spec = json.load(open(sys.argv[1]))
MD = spec.get("media_dir", ".")
W = os.path.abspath(spec.get("work_dir", "work")); os.makedirs(W, exist_ok=True)
SEGS = spec["segments"]
FG_Y = 640
ACC = "&H0062A0F0&"
LAY = spec.get("layout", {})
ZH_TOP, EN_BOTTOM = LAY.get("sub_zh_top", 1300), LAY.get("sub_en_bottom", 300)

# ---------- timeline ----------
for s in SEGS:
    s["dur"] = s["dur"] if s["kind"] == "card" else s["out"] - s["in"]
starts, t = [], 0.0
for s in SEGS:
    starts.append(t); t += s["dur"] - (s.get("fade") or 0)
TOTAL = t
ends = [starts[i] + s["dur"] - (s.get("fade") or 0) for i, s in enumerate(SEGS)]

def when(x):
    if isinstance(x, (int, float)): return float(x)
    m = re.fullmatch(r"(S|E)(\d+)([+-][\d.]+)?|END([+-][\d.]+)?", x.replace(" ", ""))
    if not m: raise ValueError(x)
    if x.startswith("END"): return TOTAL + float(m.group(4) or 0)
    base = starts[int(m.group(2))] if m.group(1) == "S" else ends[int(m.group(2))]
    return base + float(m.group(3) or 0)

# ---------- subtitles + titles (ASS) ----------
def ts(v):
    v = max(v, 0); return f"{int(v // 3600)}:{int(v % 3600 // 60):02d}:{v % 60:05.2f}"
head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ZH,Noto Sans CJK TC,72,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,2,0,1,3,2,8,70,70,{ZH_TOP},1
Style: EN,Noto Sans CJK TC,36,&H00D8D8D8,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,2,1,2,110,110,{EN_BOTTOM},1
Style: TITLE,Noto Sans CJK TC,92,&H00FFFFFF,&H00FFFFFF,&H70000000,&H96000000,1,0,0,0,100,100,3,0,1,2,4,8,60,60,330,1
Style: KICK,Noto Sans CJK TC,38,{ACC},&H00FFFFFF,&H60000000,&H96000000,1,0,0,0,100,100,6,0,1,2,2,8,60,60,250,1
Style: CREDIT,Noto Sans CJK TC,30,&H00BBBBBB,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,0,1,0,1,2,60,60,120,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ev = []
def add(style, a, b, text, mv=0, fade=(250, 250)):
    # fixed positions: libass otherwise shoves overlapping lines around at transitions
    pos = {"ZH": f"\\an8\\pos(540,{ZH_TOP})", "EN": f"\\an2\\pos(540,{1920 - EN_BOTTOM})",
           "CREDIT": f"\\an2\\pos(540,{1920 - (mv or 120)})"}.get(style, f"\\an8\\pos(540,{mv})")
    ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},{style},,0,0,0,,{{{pos}\\fad({fade[0]},{fade[1]})}}{text}")
for tt in spec.get("titles", []):
    add(tt["style"], when(tt["at"]), when(tt["until"]), tt["text"], tt.get("mv", 0), tuple(tt.get("fad", (350, 400))))
for s in spec.get("subs", []):
    seg = SEGS[s["seg"]]; o = starts[s["seg"]] - seg["in"]
    add("ZH", s["in"] + o, s["out"] + o, s["zh"], 0, (120, 120))
    if s.get("en"): add("EN", s["in"] + o, s["out"] + o, s["en"], 0, (120, 120))
open(f"{W}/subs.ass", "w").write(head + "\n".join(ev) + "\n")

# ---------- music: clean pad + soft plucks, low in the middle, resolves and fades at the end ----------
mu = spec.get("music", {})
loud_until, loud_from, bed = when(mu.get("loud_until", "S1")), when(mu.get("loud_from", f"S{len(SEGS)-1}")), mu.get("bed", 0.3)
sr = 48000; tt_ = np.arange(int(sr * (TOTAL + 0.5))) / sr
prog = [[220.0, 261.63, 329.63], [174.61, 220.0, 261.63], [196.0, 261.63, 329.63], [196.0, 246.94, 293.66]]  # Am F C G
bass = [110.0, 87.31, 130.81, 98.0]
bar = 4.0; out = np.zeros_like(tt_)
nb = int(np.ceil(TOTAL / bar))
for i in range(nb):
    last = i == nb - 1
    ch, b = (prog[0], bass[0]) if last else (prog[i % 4], bass[i % 4])
    s0, L = i * bar, (TOTAL - i * bar + 0.5) if last else bar + 1.5
    m = (tt_ >= s0) & (tt_ < s0 + L); x = tt_[m] - s0
    env = np.minimum(1, x / 1.2) * np.clip((L - x) / 1.5, 0, 1)
    out[m] += (sum(np.sin(2 * np.pi * f * x) for f in ch) * 0.22 + np.sin(2 * np.pi * b * x) * 0.3) * env
    for j, f in enumerate(ch + [ch[1] * 2] if not last else [ch[0] * 2]):   # soft plucks
        p0 = s0 + j * bar / 4; pm = (tt_ >= p0) & (tt_ < p0 + 2.0); px = tt_[pm] - p0
        out[pm] += (np.sin(2 * np.pi * f * 2 * px) + 0.2 * np.sin(2 * np.pi * f * 4 * px)) * np.exp(-px * 2.6) * 0.12 * np.minimum(1, px / 0.01)
gain = np.interp(tt_, [0, 1.5, loud_until - 1.0, loud_until + 1.5, loud_from - 1.5, loud_from + 0.5, TOTAL - 3.0, TOTAL],
                      [0, 1, 1, bed, bed, 0.9, 0.9, 0])
out = out * gain; out /= np.abs(out).max() + 1e-9; out *= 0.5
with wave.open(f"{W}/music.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes((np.stack([out, np.roll(out, 240)], 1) * 32767).astype(np.int16).tobytes())

# ---------- preview frames ----------
if "--preview" in sys.argv:
    print("total", round(TOTAL, 2), "starts", [round(x, 2) for x in starts])
    pts = [float(x) for x in sys.argv[sys.argv.index("--preview") + 1].split(",")]
    spec["_preview"] = pts

# ---------- one filter graph ----------
# every source goes through prep_media: phone HDR / 10-bit / VFR / rotation / no-audio files get a clean copy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prep_media import prepare
print("素材檢查：")
MEDIA = {}
for s in SEGS:
    if s["kind"] != "card" and s["file"] not in MEDIA:
        MEDIA[s["file"]] = prepare(os.path.join(MD, s["file"]), f"{W}/media")
inputs, fc = [], []
for i, s in enumerate(SEGS):
    d = s["dur"]
    if s["kind"] == "card":
        fc.append(f"color=c=0x0d0d0f:s=1080x1920:r=30:d={d},format=yuv420p,settb=1/30[v{i}]")
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d}[a{i}]")
        inputs += ["-f", "lavfi", "-i", "anullsrc"]   # placeholder keeps input indexes aligned
        continue
    inputs += ["-ss", f"{s['in']}", "-t", f"{d}", "-i", MEDIA[s["file"]]]
    if s["kind"] == "rotate":
        cw, chh, cx, cy = s.get("crop", [760, 608, 160, 0])
        fc.append(f"[{i}:v]crop={cw}:{chh}:{cx}:{cy},transpose=1,setsar=1,fps=30,split[o{i}][p{i}];"
                  f"[o{i}]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:2,eq=brightness=-0.25[bg{i}];"
                  f"[p{i}]scale=1080:-2[fg{i}];[bg{i}][fg{i}]overlay=0:(H-h)/2+60,format=yuv420p,settb=1/30[v{i}]")
    elif s["kind"] == "crop":
        cw, chh, cx, cy = s["crop"]; top = s.get("fg_top", 470)
        fc.append(f"[{i}:v]crop={cw}:{chh}:{cx}:{cy},setsar=1,fps=30,split[o{i}][p{i}];"
                  f"[o{i}]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:2,eq=brightness=-0.25:saturation=0.8[bg{i}];"
                  f"[p{i}]scale=1080:-2[fg{i}];[bg{i}][fg{i}]overlay=0:{top},format=yuv420p,settb=1/30[v{i}]")
    else:
        fc.append(f"[{i}:v]scale=1080:-2,crop=1080:min(ih\\,608),pad=1080:608:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,split[o{i}][p{i}];"
                  f"[o{i}]scale=-2:1920,crop=1080:1920,boxblur=40:2,eq=brightness=-0.2:saturation=0.8[bg{i}];"
                  f"[bg{i}][p{i}]overlay=0:{FG_Y},format=yuv420p,settb=1/30[v{i}]")
    if s["kind"] in ("silent", "rotate") or s.get("mute"):
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d}[a{i}]")
    else:
        vol = s.get("volume", 1.0)
        fc.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{d},asetpts=PTS-STARTPTS,volume={vol}[a{i}]")
vprev, aprev, acc = "v0", "a0", SEGS[0]["dur"]
for i in range(1, len(SEGS)):
    fd = SEGS[i - 1]["fade"]; off = acc - fd
    tr = SEGS[i - 1].get("transition", "fade")
    fc.append(f"[{vprev}][v{i}]xfade=transition={tr}:duration={fd}:offset={off:.3f}[vx{i}]")
    fc.append(f"[{aprev}][a{i}]acrossfade=d={fd}:c1=qsin:c2=qsin[ax{i}]")
    vprev, aprev, acc = f"vx{i}", f"ax{i}", off + SEGS[i]["dur"]
mi = len(SEGS)
fc.append(f"[{aprev}]asplit[dlg][key]")
fc.append(f"[{mi}:a]volume=1.0[mus]")
fc.append("[mus][key]sidechaincompress=threshold=0.05:ratio=3:attack=40:release=900:makeup=1[duck]")
fc.append(f"[dlg][duck]amix=inputs=2:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
          f"afade=t=out:st={TOTAL - 2.5:.3f}:d=2.5[aout]")
fc.append(f"[{vprev}]ass={W}/subs.ass,fade=t=out:st={TOTAL - 1.2:.3f}:d=1.2[vout]")
if spec.get("_preview"): fc.append("[aout]anullsink")
open(f"{W}/graph.txt", "w").write(";\n".join(fc))

out = spec["output"]; os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True); tmp = out[:-4] + ".tmp.mp4"
base = ["ffmpeg", "-y", "-loglevel", "error", "-nostdin", *inputs, "-i", f"{W}/music.wav", "-filter_complex_script", f"{W}/graph.txt"]
if spec.get("_preview"):
    for p in spec["_preview"]:
        r = subprocess.run(base + ["-map", "[vout]", "-ss", str(p), "-frames:v", "1", "-update", "1", f"{W}/preview_{p}.jpg"], capture_output=True, text=True); print(r.stderr[-1500:])
    print("preview frames written"); sys.exit()
r = subprocess.run(base + ["-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                           "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                           "-t", f"{TOTAL:.3f}", tmp])
if r.returncode == 0:
    os.replace(tmp, out); print("rendered", out, round(TOTAL, 2), "s")
else:
    sys.exit(r.returncode)
