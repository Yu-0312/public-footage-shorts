# Quality gates and production records

Use `scripts/make_short.py` as the production entry point. It validates the spec,
renders a candidate, inspects the actual file, and only then atomically replaces
the requested output. `_render_short.py` is an implementation detail. A command
returning 0 means the automated gates passed; it does not replace watching and
listening to the result.

## Migrating existing specs

Paths still resolve from the command's working directory. Add a `sources` list:

```json
{
  "sources": [{
    "file": "clip.mp4",
    "url": "https://example.org/original",
    "credit": "Original creator",
    "license": "Permission or license checked for this use"
  }]
}
```

Every non-card segment needs a matching entry. The ending card's CREDIT title
must name its creators and remain visible at least 1.8 seconds, or the full card
if it is shorter. This checks recorded evidence, not the legal validity of a
license. Keep checking the original source. Production paths and source URLs
are recorded locally; do not commit media or private production logs.

Both subtitle languages are required on each caption. Captions must stay inside
their source segment and must not collide after transitions move the timeline.
The bundled examples have been migrated, including two previously invalid
transition/caption boundaries.

## Defaults

| Rule | Default |
|---|---|
| Caption minimum duration | 0.6 s |
| Chinese reading rate | 12 non-whitespace characters/s |
| English reading rate | 25 non-whitespace characters/s |
| Estimated lines per language | 3 |
| Output format | 1080×1920, 30 fps, yuv420p |
| Output/source expected duration tolerance | 0.12 s |
| Audio/video duration difference | at most 0.12 s |
| Integrated loudness | −14 LUFS ±3 LU |
| Maximum true peak | −0.5 dBTP |

Reading thresholds are adjustable editorial defaults, not research claims.
Line count and subtitle block geometry use a conservative character-width
estimate. Actual fonts, face obstruction and translation fidelity require
visual review. Dark intervals are reported as warnings, since intended night
shots, black fades and end cards are valid. Waveform cut-point analysis remains
a manual review aid, not a proof that no syllable was cut.

Explicit overrides live in the spec and need a reason:

```json
{"quality": {"target_lufs": -16, "why": "Requested delivery loudness"}}
```

Unknown, nonnumeric or invalid thresholds are rejected. Overrides do not disable
structural checks. Avoid changing a threshold just to make a defect pass.

## Records and failure semantics

Each build gets an independent `work_dir/builds/<UUID>/` containing the original
effective spec, preflight measurements, render spec, renderer log, and a JSON
verification or failure report. Source fingerprints bind the checked input to
the render; sources changing during production fail verification. A successful
record includes the final file's SHA-256. Match this digest when handing off.

Only converted media is shared between builds, in `work_dir/media/`, so unchanged
HDR/VFR inputs do not need conversion again on every revision. Subtitle, music,
graph and candidate files remain isolated per build.

`build_log.jsonl` and `BUILD_LOG.md` at `work_dir` record starts and terminal
states (`passed`, `blocked`, `preview`). Starts without a terminal event expose
an interrupted/killed process. Appends and Markdown summary generation use a
filesystem lock on macOS/Linux. Each gate checks the candidate, not a stale
previous output. A blocked rebuild preserves any previous good release. A
partially rendered candidate never takes its final name.

Previews also run preflight, but never become released videos. Existing renders
can be rechecked without publishing:

```bash
python3 scripts/verify_short.py spec.json video.mp4 --report work/recheck.json
```

The media preparation CLI exits nonzero when any input fails. Prepared filenames
include a digest of the canonical source path; metadata records source identity,
nanosecond modification time, size and conversion recipe version. Original media
is never overwritten.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests create local synthetic media. They cover same-name cache collisions and
reuse, CLI failure status, subtitle faults, source metadata/ranges, a normal
release, preserving a previous release on failure, source changes, and an actual
wrong-format candidate injected before the real verifier. No network/API key or
Whisper model is required.
