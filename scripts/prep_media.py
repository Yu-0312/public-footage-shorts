#!/usr/bin/env python3
"""prep_media.py — make any footage safe to cut: drop it in raw/, get a clean copy only if it needs one.

  python3 scripts/prep_media.py raw/*            # check + fix every file, print what was done
  python3 scripts/prep_media.py raw/IMG_0412.MOV --check   # only report, change nothing

What it catches (typical phone footage) and what it does:
  HDR (PQ / HLG, Dolby Vision)   -> tone-mapped to SDR BT.709 (colours no longer washed out)
  10/12-bit, 4:2:2, odd pix_fmt  -> 8-bit yuv420p
  variable frame rate (VFR)      -> constant frame rate, so in/out times stay where you put them
  rotation metadata              -> rotation applied to the pixels (picture stands the way the phone showed it)
  interlaced                     -> deinterlaced
  no audio track                 -> silent stereo track added (the editor expects one)
  odd width/height               -> made even
A file with none of these is used as is, untouched. Fixed copies go to work/media/ and are reused
until the source changes. Times you read off a player for the original stay valid on the copy.

make_short.py calls this automatically for every file in a spec, so this command is only needed
to look at the footage first (contact sheets, crop coordinates): measure on the files it returns.
"""
import hashlib
import json, os, subprocess, sys
import uuid

TARGET_FPS = 30


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{path}: ffprobe could not read it ({r.stderr.strip()[:200]})")
    return json.loads(r.stdout)


def frac(s):
    try:
        a, b = s.split("/"); return float(a) / float(b) if float(b) else 0.0
    except Exception:
        return 0.0


def is_vfr(path, v):
    """Frame-to-frame spacing over the first ~10 s. Phones vary it; a CFR file does not."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+10",
                        "-show_entries", "packet=pts_time", "-of", "csv=p=0", path], capture_output=True, text=True)
    pts = sorted(float(x) for line in r.stdout.splitlines() for x in line.split(",")[:1]
                 if x not in ("", "N/A"))
    if len(pts) < 20:
        return abs(frac(v.get("r_frame_rate", "0")) - frac(v.get("avg_frame_rate", "0"))) > 0.05
    d = [b - a for a, b in zip(pts, pts[1:]) if b > a]
    med = sorted(d)[len(d) // 2]
    off = sum(1 for x in d if abs(x - med) > 0.2 * med)
    return off / len(d) > 0.02


def rotation(v):
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(round(float(sd["rotation"]))) % 360
    return int(v.get("tags", {}).get("rotate", 0)) % 360


def inspect(path):
    info = probe(path)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    if not vs:
        raise RuntimeError(f"{path}: no video stream")
    v = vs[0]
    has_audio = any(s.get("codec_type") == "audio" for s in info["streams"])
    trc, prim, pix = v.get("color_transfer", ""), v.get("color_primaries", ""), v.get("pix_fmt", "")
    dovi = any("DOVI" in (sd.get("side_data_type") or "") or "Dolby" in (sd.get("side_data_type") or "")
               for sd in v.get("side_data_list", []) or [])
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    issues = {}
    if trc in ("smpte2084", "arib-std-b67") or dovi:
        issues["hdr"] = {"smpte2084": "HDR10/PQ", "arib-std-b67": "HLG"}.get(trc, "Dolby Vision")
    elif prim == "bt2020":
        issues["wide_gamut"] = "BT.2020 SDR"
    if pix != "yuv420p":
        issues["pix_fmt"] = pix
    if is_vfr(path, v):
        issues["vfr"] = f"avg {frac(v.get('avg_frame_rate', '0')):.2f} fps"
    rot = rotation(v)
    if rot:
        issues["rotation"] = rot
    if v.get("field_order") not in (None, "", "progressive", "unknown"):
        issues["interlaced"] = v["field_order"]
    if not has_audio:
        issues["no_audio"] = True
    if w % 2 or h % 2:
        issues["odd_size"] = f"{w}x{h}"
    fps = frac(v.get("avg_frame_rate", "0"))
    shown_w, shown_h = (h, w) if rot in (90, 270) else (w, h)
    return {"file": path, "codec": v.get("codec_name"), "size": f"{shown_w}x{shown_h}", "fps": round(fps, 3),
            "duration": round(float(info["format"].get("duration", 0) or 0), 3), "issues": issues,
            "trc": trc, "has_audio": has_audio}


LABEL = {"hdr": "HDR→SDR", "wide_gamut": "BT.2020→BT.709", "pix_fmt": "→8-bit yuv420p", "vfr": "VFR→CFR",
         "rotation": "套用旋轉", "interlaced": "去交錯", "no_audio": "補靜音音軌", "odd_size": "尺寸改偶數"}


def describe(rep):
    if not rep["issues"]:
        return "OK，直接使用"
    parts = []
    for k, val in rep["issues"].items():
        extra = f"（{val}）" if val is not True else ""
        parts.append(LABEL[k] + extra)
    return "、".join(parts)


def build_cmd(rep, out):
    iss, vf = rep["issues"], []
    if "interlaced" in iss:
        vf.append("yadif")
    if "hdr" in iss:
        tin = "arib-std-b67" if rep["trc"] == "arib-std-b67" else "smpte2084"
        # reference white at 203 nits (BT.2408); mobius keeps normal tones as they were and only
        # compresses highlights — closest to the SDR original in round-trip tests (hable runs brighter)
        vf += ["format=yuv444p16le", f"zscale=tin={tin}:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=203", "format=gbrpf32le",
               "zscale=p=bt709", "tonemap=tonemap=mobius:desat=0", "zscale=t=bt709:m=bt709:r=tv"]
    elif "wide_gamut" in iss:
        vf += ["format=yuv444p16le", "zscale=pin=bt2020:min=bt2020nc:rin=tv:p=bt709:m=bt709:t=bt709:r=tv"]
    vf += [f"fps={TARGET_FPS}", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "setsar=1", "format=yuv420p"]
    # rotation: ffmpeg applies it automatically before the filters (autorotate is on by default)
    cmd = ["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-i", rep["file"]]
    if not rep["has_audio"]:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += ["-map", "0:v:0", "-map", "0:a:0" if rep["has_audio"] else "1:a", "-vf", ",".join(vf),
            "-fps_mode", "cfr", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-af", "aresample=async=1:first_pts=0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", str(rep["duration"]), "-dn", "-sn", "-map_metadata", "-1", "-movflags", "+faststart", out]
    return cmd


def prepare(path, out_dir="work/media", verbose=True):
    """Return a path that is safe to cut: the original if it has no issues, else a fixed copy."""
    rep = inspect(path)
    if not rep["issues"]:
        if verbose: print(f"  {os.path.basename(path)}: {describe(rep)}")
        return path
    os.makedirs(out_dir, exist_ok=True)
    # Different directories (and .mov/.mp4 with the same stem) must not share
    # a cache entry. Version the recipe too, so filter changes invalidate it.
    identity = os.path.realpath(path)
    suffix = hashlib.sha256(identity.encode()).hexdigest()[:20]
    stem = os.path.splitext(os.path.basename(path))[0] + '-' + suffix
    out, meta = os.path.join(out_dir, stem + ".mp4"), os.path.join(out_dir, stem + ".prep.json")
    st = os.stat(path); key = {"src": identity, "mtime_ns": st.st_mtime_ns, "size": st.st_size, "fps": TARGET_FPS, "recipe": 2}
    cached = None
    try:
        with open(meta) as f: cached = json.load(f)
    except (OSError, ValueError):
        pass
    if os.path.exists(out) and isinstance(cached, dict) and cached.get("key") == key:
        if verbose: print(f"  {os.path.basename(path)}: {describe(rep)}（沿用已轉好的檔）")
        return out
    if verbose: print(f"  {os.path.basename(path)}: {describe(rep)} → 轉檔中…", flush=True)
    tmp = out[:-4] + '.' + uuid.uuid4().hex + ".tmp.mp4"
    r = subprocess.run(build_cmd(rep, tmp), capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp): os.unlink(tmp)
        raise RuntimeError(f"{path}: conversion failed\n{r.stderr[-1500:]}")
    os.replace(tmp, out)
    meta_tmp = meta + '.' + uuid.uuid4().hex + '.tmp'
    with open(meta_tmp, 'w') as f:
        json.dump({"key": key, "report": rep}, f, ensure_ascii=False, indent=1)
    os.replace(meta_tmp, meta)
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__); sys.exit(1)
    failed = False
    for p in args:
        if os.path.isdir(p) or os.path.basename(p).startswith("."):
            continue
        try:
            if "--check" in sys.argv:
                rep = inspect(p)
                print(f"  {os.path.basename(p)}: {rep['codec']} {rep['size']} {rep['fps']}fps {rep['duration']}s — {describe(rep)}")
            else:
                print("   →", prepare(p))
        except (RuntimeError, OSError, ValueError) as e:
            print("  ✗", e)
            failed = True
    sys.exit(1 if failed else 0)
