#!/usr/bin/env python3
"""Internal renderer. Use make_short.py for validation, gates and delivery.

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
  # audio: every kind keeps the source audio except "silent" or an explicit "mute": true
  #        (a source with no audio track is reported and plays music only)
  # kind: box = 16:9 centred on a blurred copy | silent = box, muted
  #       rotate = crop [crop] then turn 90° clockwise — only for footage that lies sideways even in a player
  #                (side-mounted cameras); phone rotation metadata is applied automatically, do not use rotate for it
  #       crop = crop [w,h,x,y] (one panel of a picture-in-picture layout), fit width, top at fg_top
  #       card = dark end card
  # "layout": {"sub_zh_top": 1300, "sub_en_bottom": 300}   # move subtitles clear of a tall picture
  # Footage: any format. Phone files (HDR, 10-bit, VFR, rotation, no audio) are fixed automatically
  # by prep_media.py before cutting; crop coordinates are measured on the picture as a player shows it.
  # Same-source continuation across a layout change: next "in" = previous "out" - fade, so the overlap is identical audio
  # "in"/"out" = time in the ORIGINAL SOURCE FILE (same axis as the segment's in/out), NOT seconds
  # inside the segment. Must fall within that segment's [in, out]; checked, bad values stop the render.
  "subs":   [{"seg": 1, "in": 2.57, "out": 3.97, "zh": "中文", "en": "English"}],
  "titles": [{"style": "TITLE", "at": "S0+0.9", "until": "E0", "text": "第一行\\N第二行", "mv": 370}],
  # "mv" = pixels; TITLE / KICK are measured FROM THE TOP, CREDIT is measured FROM THE BOTTOM.
  # at/until: "S<i>+x" start of segment i, "E<i>-x" end of segment i, "END-x" end of video
  # music: 不寫這個鍵 = 只有原聲，不加任何聲音。寫了就要有 {file: 你生成的配樂} 或吃內建合成器。
  "music":  {"file": "music.wav", "loud_until": "S2", "loud_from": "S6", "bed": 0.3},
  # "ambience_boost": 1.35   # floor for segments that keep their sound; raise it if the source is very quiet
}
"""
import json, os, re, subprocess, sys, wave
import numpy as np
from quality import policy

spec = json.load(open(sys.argv[1]))
QUALITY = policy(spec)
MD = spec.get("media_dir", ".")
W = os.path.abspath(spec.get("work_dir", "work")); os.makedirs(W, exist_ok=True)
SEGS = spec["segments"]
FG_Y = 640
ACC = "&H0062A0F0&"
LAY = spec.get("layout", {})
ZH_TOP, EN_BOTTOM = LAY.get("sub_zh_top", 1300), LAY.get("sub_en_bottom", 300)

# ---------- timeline ----------
def fatal(msg):
    raise SystemExit("spec 錯誤：" + msg)

for s in SEGS:
    s["dur"] = s["dur"] if s["kind"] == "card" else s["out"] - s["in"]
    if s.get("out", 0) <= s.get("in", 0) and s["kind"] != "card":
        fatal(f'段落 out（{s["out"]}）必須大於 in（{s["in"]}）：{s.get("file")}')
# fade 一律補 0，且不能吃掉段落太多（否則下一段時間軸會倒退、xfade 會拿到負 offset）
for i, s in enumerate(SEGS):
    fd = s.get("fade") or 0
    if fd and s["kind"] == "card" and i == len(SEGS) - 1:
        fd = 0                       # 最後一張卡沒有「下一段」，它的 fade 不生效
    s["fade"] = max(0.0, min(float(fd), 0.4 * s["dur"])) if s["dur"] > 0 else 0.0
starts, t = [], 0.0
for s in SEGS:
    starts.append(t); t += s["dur"] - s["fade"]
    if s["dur"] - s["fade"] <= 0:
        fatal("段落長度扣掉 fade 後必須大於 0：第 %d 段" % len(starts))
TOTAL = t
ends = [starts[i] + s["dur"] - s["fade"] for i, s in enumerate(SEGS)]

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
for n, s in enumerate(spec.get("subs", []), 1):
    j = s.get("seg")
    if not isinstance(j, int) or not 0 <= j < len(SEGS):
        fatal(f"第 {n} 句字幕的 seg 指到不存在的段落：{j}")
    seg = SEGS[j]
    if seg["kind"] == "card":
        fatal(f"第 {n} 句字幕掛在結尾卡（第 {j} 段）上，卡片上不會有字幕")
    # subs 的時間是「原始素材檔」時間軸，不是段落內秒數
    if not (s["in"] < s["out"]):
        fatal(f'第 {n} 句字幕 in（{s["in"]}）必須小於 out（{s["out"]}）')
    if s["in"] < seg["in"] or s["out"] > seg["out"]:
        fatal(f'第 {n} 句字幕 {s["in"]}–{s["out"]} 超出第 {j} 段「{seg["file"]}」的 {seg["in"]}–{seg["out"]}'
              "（subs 是原始檔時間軸，不是段落內秒數）")
    o = starts[j] - seg["in"]
    add("ZH", s["in"] + o, s["out"] + o, s["zh"], 0, (120, 120))
    if s.get("en"): add("EN", s["in"] + o, s["out"] + o, s["en"], 0, (120, 120))
open(f"{W}/subs.ass", "w").write(head + "\n".join(ev) + "\n")

# ---------- music: 只放「你（模型）生成的配樂」；spec 沒寫 music 就完全不加聲音 ----------
mu = spec.get("music", {}) or {}
MUSIC_FILE = mu.get("file")               # 自己生成的配樂檔（wav/mp3/flac），相對 spec 或絕對路徑
MUSIC = bool(mu) or bool(MUSIC_FILE)
if not MUSIC:
    print("配樂：沒有（spec 沒寫 music）→ 只輸出原聲，不加入任何聲音")

srf = 48000

# 音量曲線的關鍵時間點（只有一段或總長很短時要防呆，否則 np.interp 會亂插）
_last = f"S{max(0, len(SEGS) - 1)}"
loud_until = when(mu.get("loud_until", f"S{min(1, len(SEGS) - 1)}"))
loud_from = when(mu.get("loud_from", _last))
bed = mu.get("bed", 0.3)
if not loud_until < loud_from:
    loud_until, loud_from = min(loud_until, loud_from), max(loud_until, loud_from)
if loud_from - loud_until < 2.0:          # 沒有足夠空間做「小聲的中段」，就不要做
    loud_until = loud_from = TOTAL / 2
if TOTAL <= 3.0:
    loud_until = loud_from = TOTAL * 0.6


def fatal_audio(msg):
    raise SystemExit("配樂錯誤：" + msg)


def music_curve(n):
    """開場大聲、中段 bed、結尾淡出。只用來套配樂軌，不會碰原聲。"""
    tt = np.arange(n) / srf
    xp = np.array([0, 1.5, loud_until - 1.0, loud_until + 1.5, loud_from - 1.5, loud_from + 0.5, TOTAL - 3.0, TOTAL], float)
    fp = np.array([0, 1, 1, bed, bed, 0.9, 0.9, 0], float)
    xp = np.clip(xp, 0, max(TOTAL, 1e-3)); xp = np.maximum.accumulate(xp)
    keep = np.concatenate(([True], np.diff(xp) > 1e-6))
    return np.interp(tt, xp[keep], fp[keep])


def write_music(track):
    with wave.open(f"{W}/music.wav", "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(srf)
        w.writeframes((np.clip(track, -1, 1) * 32767).astype(np.int16).tobytes())


if not MUSIC:
    write_music(np.zeros((int(srf * (TOTAL + 0.5)), 2)))       # 全零軌，混音時等於沒有配樂
elif MUSIC_FILE:
    src = MUSIC_FILE if os.path.isabs(MUSIC_FILE) else os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), MUSIC_FILE)
    if not os.path.exists(src):
        fatal_audio(f"找不到 {src}。要有配樂就自己生成一段放進來；不要有配樂就拿掉 spec 的 music。")
    p = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-t", f"{TOTAL + 0.5:.3f}", "-ar", str(srf), "-ac", "2",
                        "-c:a", "pcm_s16le", f"{W}/music_raw.wav"], capture_output=True, text=True)
    if p.returncode != 0:
        fatal_audio(f"讀不進來 {src}：{p.stderr.strip()[:200]}")
    with wave.open(f"{W}/music_raw.wav", "rb") as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768.0
        a = a.reshape(-1, w.getnchannels()).mean(1)
    n = int(srf * (TOTAL + 0.5))
    if len(a) < n:
        a = np.pad(a, (0, n - len(a)))                        # 比片短就補靜音，配樂不能決定成片長度
    a = a[:n]
    peak = float(np.max(np.abs(a)))
    if peak < 1e-3:
        fatal_audio(f"{src} 幾乎無聲（峰值 {20 * np.log10(peak + 1e-9):.0f} dB）——那不算配樂")
    a = a / peak * music_curve(n)
    print(f"配樂：使用你生成的檔案 {os.path.basename(src)}")
    write_music(np.stack([a, a], 1))
else:
    # 沒有給檔案的 music：用內建合成器做和弦墊＋撥弦，曲線照 music_curve
    tt_ = np.arange(int(srf * (TOTAL + 0.5))) / srf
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
    out = out / (np.abs(out).max() + 1e-9) * music_curve(len(tt_)) * 0.5
    print("配樂：使用內建合成器（music 區塊未指定 file）")
    write_music(np.stack([out, np.roll(out, 240)], 1))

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
MEDIA, HAVE_AUDIO = {}, {}
for s in SEGS:
    if s["kind"] != "card" and s["file"] not in MEDIA:
        raw_path = os.path.join(MD, s["file"])
        MEDIA[s["file"]] = prepare(raw_path, spec.get('media_cache_dir', f"{W}/media"))
        # prep_media 會替「沒有音軌」的檔補一條全零音軌，所以不能看轉好的檔，要看原始檔
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                            "-of", "csv=p=0", raw_path], capture_output=True, text=True)
        HAVE_AUDIO[s["file"]] = bool(p.stdout.strip())
inputs, fc, NO_AUDIO_SEGS, MUTED_SEGS = [], [], [], []
SOUND_SEGS = []                                     # 真的有原聲的段落數
AMB_VOL = float(spec.get("ambience_boost", 1.35))   # quiet ambience (waves, wind) gets at least this much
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
    if s["kind"] == "silent" or s.get("mute"):
        if HAVE_AUDIO.get(s["file"], False) and s["kind"] == "silent":
            MUTED_SEGS.append(i)                    # 素材有音軌卻被標成 silent：聲音被你自己丟掉了
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d}[a{i}]")
    elif not HAVE_AUDIO.get(s["file"], True):
        NO_AUDIO_SEGS.append(i)
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d}[a{i}]")
    else:
        SOUND_SEGS.append(i)
        vol = s.get("volume", 1.0)
        # 音量小的環境音（浪聲、風聲、街聲）先補回一段，否則接上人聲段落會被 loudnorm 壓到聽不見
        # Explicit per-segment attenuation must remain attenuation.
        vol = float(vol)
        fc.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{d},asetpts=PTS-STARTPTS,volume={vol}[a{i}]")
if MUTED_SEGS:
    print("  ⚠ 這些段落素材本身有聲音，卻被 spec 標成 silent，聲音會被歸零："
          + "、".join(f"第 {i} 段（{SEGS[i]['file']}）" for i in MUTED_SEGS))
if NO_AUDIO_SEGS:
    print("  ⚠ 這些段落素材沒有音軌：" + "、".join(f"第 {i} 段（{SEGS[i]['file']}）" for i in NO_AUDIO_SEGS)
          + ("，會放配樂" if MUSIC else "，而成片也沒有配樂"))
if not SOUND_SEGS and not MUSIC:
    raise SystemExit("聲音錯誤：沒有任何一段有原聲，spec 又沒寫 music，成片會完全無聲。"
                     "要嘛改用有聲音的素材，要嘛自己生成配樂寫進 music.file，要嘛明確接受無聲片。")
vprev, aprev, acc = "v0", "a0", SEGS[0]["dur"]
for i in range(1, len(SEGS)):
    fd = SEGS[i - 1]["fade"]; off = acc - fd
    tr = SEGS[i - 1].get("transition", "fade")
    fc.append(f"[{vprev}][v{i}]xfade=transition={tr}:duration={fd}:offset={off:.3f}[vx{i}]")
    fc.append(f"[{aprev}][a{i}]acrossfade=d={fd}:c1=qsin:c2=qsin[ax{i}]")
    vprev, aprev, acc = f"vx{i}", f"ax{i}", off + SEGS[i]["dur"]
mi = len(SEGS)
_fo = max(0.0, min(2.5, TOTAL * 0.5))
_MIX = f"loudnorm=I={QUALITY['target_lufs']}:TP=-1.5:LRA=11,aresample=48000," + f"afade=t=out:st={max(0.0, TOTAL - _fo):.3f}:d={_fo:.3f}[aout]"
if not MUSIC:
    # 沒有配樂：只輸出原聲，不做側鏈、不混任何東西，只調到 -14 LUFS 並淡出
    fc.append(f"[{aprev}]volume=6dB,dynaudnorm=f=250:g=5:p=0.9:m=6,{_MIX}")   # 環境音小又忽大忽小：先推一口氣，再做輕微自動增益
else:
    fc.append(f"[{aprev}]asplit[dlg][key]")
    fc.append(f"[{mi}:a]volume=1.0[mus]")
    # 只在原聲夠大時把配樂壓到 bed 以下，沒聲音的段落配樂照常跑
    fc.append(f"[mus][key]sidechaincompress=threshold=0.12:ratio=4:attack=50:release=800,volume={mu.get('bed', 0.3):.2f}[duck]")
    fc.append("[dlg]volume=2.5dB[dlgv]")          # 有音軌的段落原聲提高一點
    fc.append(f"[dlgv][duck]amix=inputs=2:normalize=0:duration=first,{_MIX}")
fc.append(f"[{vprev}]ass={W}/subs.ass,fade=t=out:st={TOTAL - 1.2:.3f}:d=1.2[vout]")
if spec.get("_preview"): fc.append("[aout]anullsink")
open(f"{W}/graph.txt", "w").write(";\n".join(fc))

out = spec["output"]; os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True); tmp = out[:-4] + ".tmp.mp4"
base = ["ffmpeg", "-y", "-loglevel", "error", "-nostdin", *inputs, "-i", f"{W}/music.wav", "-filter_complex_script", f"{W}/graph.txt"]
if spec.get("_preview"):
    for p in spec["_preview"]:
        r = subprocess.run(base + ["-map", "[vout]", "-ss", str(p), "-frames:v", "1", "-update", "1", f"{W}/preview_{p}.jpg"], capture_output=True, text=True)
        if r.returncode: print(r.stderr[-1500:], file=sys.stderr); sys.exit(r.returncode)
    print("preview frames written"); sys.exit()
r = subprocess.run(base + ["-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                           "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                           "-t", f"{TOTAL:.3f}", tmp])
if r.returncode == 0:
    os.replace(tmp, out); print("rendered", out, round(TOTAL, 2), "s")
else:
    sys.exit(r.returncode)
