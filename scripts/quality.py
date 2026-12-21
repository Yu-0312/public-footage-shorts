"""Measurable release gates. No network, no subjective quality score."""
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import unicodedata

VERSION = 1
DEFAULTS = {'min_caption_s': 0.6, 'zh_cps': 12.0, 'en_cps': 25.0,
            'max_lines': 3, 'target_lufs': -14.0, 'lufs_tolerance': 3.0,
            'max_true_peak_db': -0.5, 'duration_tolerance_s': 0.12}


class QualityError(ValueError):
    pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def command(args):
    p = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=600)
    if p.returncode: raise QualityError(p.stderr[-3000:] or p.stdout[-3000:])
    return p


def probe(path):
    return json.loads(command(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path]).stdout)


def number(value, name, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise QualityError(f'{name}: expected a finite number')
    if minimum is not None and value < minimum: raise QualityError(f'{name}: must be >= {minimum}')
    return float(value)


def policy(spec):
    values = dict(DEFAULTS)
    overrides = spec.get('quality', {})
    if not isinstance(overrides, dict): raise QualityError('quality must be an object')
    if overrides:
        if not str(overrides.get('why', '')).strip(): raise QualityError('quality overrides need a written why')
        unknown = set(overrides) - set(DEFAULTS) - {'why'}
        if unknown: raise QualityError(f'unknown quality keys: {sorted(unknown)}')
        for key in set(overrides) & set(DEFAULTS):
            values[key] = number(overrides[key], 'quality.' + key)
        for key in ('min_caption_s','zh_cps','en_cps','max_lines','lufs_tolerance','duration_tolerance_s'):
            if values[key] <= 0: raise QualityError(f'quality.{key} must be positive')
        if int(values['max_lines']) != values['max_lines']: raise QualityError('max_lines must be an integer')
        if values['max_true_peak_db'] > 0: raise QualityError('max_true_peak_db must be <= 0')
    return values


def timeline(spec):
    segments = spec.get('segments')
    if not isinstance(segments, list) or not segments: raise QualityError('segments must be a nonempty list')
    starts, ends, total = [], [], 0.0
    for i, seg in enumerate(segments):
        if not isinstance(seg,dict): raise QualityError(f'segment {i}: must be an object')
        kind = seg.get('kind')
        if kind not in ('box','silent','crop','rotate','card'): raise QualityError(f'segment {i}: unknown kind {kind}')
        if kind == 'card':
            dur = number(seg.get('dur'), f'segment {i}.dur', 0.001)
        else:
            tin = number(seg.get('in'), f'segment {i}.in', 0)
            tout = number(seg.get('out'), f'segment {i}.out', 0)
            dur = tout - tin
            if dur <= 0: raise QualityError(f'segment {i}: out must exceed in')
            if not isinstance(seg.get('file'), str) or not seg['file']: raise QualityError(f'segment {i}: missing file')
        fade = number(seg.get('fade') or 0, f'segment {i}.fade', 0)
        fade = 0 if i == len(segments)-1 else min(fade, 0.4*dur)
        starts.append(total); total += dur - fade; ends.append(total)
    return starts, ends, total


def when(value, starts, ends, total):
    if isinstance(value, (float,int)) and not isinstance(value,bool): return number(value,'title time',0)
    if not isinstance(value,str): raise QualityError('invalid title time')
    m = re.fullmatch(r'(S|E)(\d+)([+-][\d.]+)?|END([+-][\d.]+)?', value.replace(' ',''))
    if not m: raise QualityError(f'invalid title time {value}')
    try:
        return total+float(m[4] or 0) if value.startswith('END') else (starts if m[1]=='S' else ends)[int(m[2])]+float(m[3] or 0)
    except (ValueError,IndexError) as e: raise QualityError(f'invalid title time {value}') from e


def plain(text):
    return re.sub(r'\{[^}]*\}', '', text).replace('\\N','\n').replace('\\n','\n')


def text_lines(text, size, width):
    # Conservative estimate for preflight, not a claim about actual glyph bounds.
    lines = 0
    for line in plain(text).split('\n'):
        units = sum(1.0 if unicodedata.east_asian_width(c) in ('F','W') else 0.55 for c in line)
        lines += max(1, math.ceil(units*size/width))
    return lines


def validate_spec(spec, check_files=True):
    if not isinstance(spec,dict): raise QualityError('spec must be an object')
    p = policy(spec)
    starts, ends, total = timeline(spec)
    segments = spec['segments']
    if segments[-1]['kind'] != 'card': raise QualityError('last segment must be a credit card')
    rows = []
    layout = spec.get('layout', {})
    if not isinstance(layout,dict): raise QualityError('layout must be an object')
    zh_top, en_bottom = layout.get('sub_zh_top',1300), layout.get('sub_en_bottom',300)
    number(zh_top,'sub_zh_top',0); number(en_bottom,'sub_en_bottom',0)
    subs,titles=spec.get('subs',[]),spec.get('titles',[])
    if not isinstance(subs,list) or not isinstance(titles,list): raise QualityError('subs and titles must be lists')
    for i, sub in enumerate(subs):
        if not isinstance(sub,dict): raise QualityError(f'caption {i}: must be an object')
        j = sub.get('seg')
        if isinstance(j,bool) or not isinstance(j,int) or not 0<=j<len(segments): raise QualityError(f'caption {i}: invalid segment')
        seg = segments[j]
        if seg['kind']=='card': raise QualityError(f'caption {i}: cannot attach to card')
        a,b = number(sub.get('in'),f'caption {i}.in',0),number(sub.get('out'),f'caption {i}.out',0)
        if not seg['in'] <= a < b <= seg['out']: raise QualityError(f'caption {i}: outside source segment')
        dur = b-a
        if dur+1e-8 < p['min_caption_s']: raise QualityError(f'caption {i}: {dur:.3f}s below minimum {p["min_caption_s"]}s')
        counts = {}
        for lang,size,width in (('zh',72,940),('en',36,860)):
            text = sub.get(lang)
            if not isinstance(text,str) or not plain(text).strip(): raise QualityError(f'caption {i}: missing {lang}')
            count = len(re.sub(r'\s','',plain(text)))
            if count/dur > p[lang+'_cps']: raise QualityError(f'caption {i}: {lang} reading speed {count/dur:.1f} > {p[lang+"_cps"]} chars/s')
            counts[lang] = text_lines(text,size,width)
            if counts[lang] > p['max_lines']: raise QualityError(f'caption {i}: {lang} estimated line count {counts[lang]} > {p["max_lines"]}')
        zh_end = zh_top + counts['zh']*86.4
        en_start = 1920-en_bottom-counts['en']*43.2
        if zh_end+12 > en_start or 1920-en_bottom>1860:
            raise QualityError(f'caption {i}: estimated text blocks overlap or leave safe area; adjust layout/text')
        a,b = starts[j]+a-seg['in'],starts[j]+b-seg['in']
        rows.append((a,b,i))
    ordered = sorted(rows)
    for left,right in zip(ordered,ordered[1:]):
        if right[0] < left[1]-0.02: raise QualityError(f'captions {left[2]} and {right[2]} overlap on the output timeline')
    credits=[]
    for i,title in enumerate(titles):
        if not isinstance(title,dict): raise QualityError(f'title {i}: must be an object')
        a=when(title.get('at'),starts,ends,total); b=when(title.get('until'),starts,ends,total)
        if not 0<=a<b<=total+0.02: raise QualityError(f'title {i}: outside output timeline')
        if title.get('style') not in ('TITLE','KICK','CREDIT'): raise QualityError(f'title {i}: invalid style')
        if not isinstance(title.get('text'),str) or not title['text'].strip(): raise QualityError(f'title {i}: missing text')
        if title['style']=='CREDIT' and starts[-1]-0.02<=a<=total-min(1.8,segments[-1]['dur']) and b>=total-0.2:
            credits.append(plain(title['text']))
    if not credits: raise QualityError('missing CREDIT title spanning the ending card')
    sources=spec.get('sources',[])
    if not isinstance(sources,list): raise QualityError('sources must be a list')
    named = {}
    for entry in sources:
        if not isinstance(entry,dict): raise QualityError('sources entry must be an object')
        for key in ('file','url','credit','license'):
            if not isinstance(entry.get(key),str) or not entry[key].strip(): raise QualityError(f'sources entry missing {key}')
        if entry['file'] in named: raise QualityError('duplicate sources file '+entry['file'])
        named[entry['file']]=entry
    fingerprints={}
    media_dir=Path(spec.get('media_dir','.'))
    for i,seg in enumerate(segments):
        if seg['kind']=='card': continue
        if seg['file'] not in named: raise QualityError(f'segment {i}: no source/credit/license record for {seg["file"]}')
        if not any(named[seg['file']]['credit'].casefold() in c.casefold() for c in credits):
            raise QualityError(f'segment {i}: source credit missing from ending card')
        if check_files:
            path=media_dir/seg['file']
            if not path.is_file(): raise QualityError('missing input '+str(path))
            if str(path) not in fingerprints:
                info=probe(path)
                if not any(s.get('codec_type')=='video' for s in info['streams']): raise QualityError('no video '+str(path))
                fingerprints[str(path)]={'sha256':sha256(path),'duration':float(info['format']['duration'])}
            if seg['out']>fingerprints[str(path)]['duration']+0.05: raise QualityError(f'segment {i}: extends past source duration')
    return {'expected_duration_s':round(total,6),'caption_count':len(rows),'source_fingerprints':fingerprints,
            'policy':p,'overrides':spec.get('quality',{}),'width_check':'conservative estimate; visual review still required'}


def verify_video(path,spec,preflight=None):
    preflight=preflight or validate_spec(spec)
    p=preflight['policy']; checks=[]; warnings=[]
    def check(name,passed,detail): checks.append({'name':name,'passed':bool(passed),'detail':detail})
    try:
        info=probe(path)
        video=next(s for s in info['streams'] if s.get('codec_type')=='video')
        audio=next((s for s in info['streams'] if s.get('codec_type')=='audio'),None)
        check('video_format',(video.get('width'),video.get('height'),video.get('pix_fmt'))==(1080,1920,'yuv420p'),
              {k:video.get(k) for k in ('width','height','pix_fmt')})
        num,den=video['avg_frame_rate'].split('/')
        check('frame_rate',abs(float(num)/float(den)-30)<0.01,video['avg_frame_rate'])
        duration=float(info['format']['duration'])
        check('duration',abs(duration-preflight['expected_duration_s'])<=p['duration_tolerance_s'],
              {'actual':duration,'expected':preflight['expected_duration_s']})
        check('audio_track',audio is not None,'audio stream present' if audio else 'missing audio')
        if audio:
            av_delta=abs(float(video.get('duration',duration))-float(audio.get('duration',duration)))
            check('av_duration',av_delta<=p['duration_tolerance_s'],{'delta_s':av_delta})
        measured=command(['ffmpeg','-hide_banner','-nostdin','-xerror','-i',path,
                          '-vf','blackdetect=d=0.3:pix_th=0.05',
                          '-af',f'loudnorm=I={p["target_lufs"]}:TP=-1.5:LRA=11:print_format=json',
                          '-f','null','-'])
        matches=re.findall(r'\{\s*"input_i".*?\}',measured.stderr,re.S)
        if not matches: raise QualityError('could not obtain loudness measurement')
        loud=json.loads(matches[-1]); integrated=float(loud['input_i']); peak=float(loud['input_tp'])
        check('audible_audio',math.isfinite(integrated) and integrated>-60,{'integrated_lufs':loud['input_i']})
        check('loudness',math.isfinite(integrated) and abs(integrated-p['target_lufs'])<=p['lufs_tolerance'],
              {'integrated_lufs':loud['input_i'],'target':p['target_lufs'],'tolerance':p['lufs_tolerance']})
        check('true_peak',math.isfinite(peak) and peak<=p['max_true_peak_db'],{'dbtp':loud['input_tp'],'maximum':p['max_true_peak_db']})
        check('decode',True,'entire render decoded with ffmpeg -xerror')
        blacks=re.findall(r'black_start:[^\n]+',measured.stderr)
        if blacks: warnings.append({'name':'dark_intervals','detail':blacks,'action':'inspect frames; may be intended dark footage, transitions or end card'})
        for source,fp in preflight['source_fingerprints'].items():
            check('source_unchanged',sha256(source)==fp['sha256'],source)
    except (OSError,ValueError,KeyError,ArithmeticError,StopIteration,subprocess.SubprocessError) as e:
        check('inspection',False,str(e))
    return {'schema_version':VERSION,'passed':bool(checks) and all(c['passed'] for c in checks),
            'checks':checks,'warnings':warnings,'visual_review_required':True}


def append_log(root,entry):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    # Lock append + summary as one transaction for concurrent builds sharing work_dir.
    import fcntl
    with open(root/'build_log.jsonl','a+',encoding='utf-8') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        f.write(json.dumps(entry,ensure_ascii=False,allow_nan=False)+'\n');f.flush();os.fsync(f.fileno())
        f.seek(0); records=[json.loads(line) for line in f if line.strip()]
        lines=['# Build log','','A passed build still needs human visual/audio review.','',
               '| Time (UTC) | Build | Status | Detail |','|---|---|---|---|']
        for row in records:
            detail=str(row.get('error') or row.get('output') or '').replace('|','\\|').replace('\n',' ')[:240]
            lines.append(f'| {row["at"]} | {row["build_id"]} | {row["status"]} | {detail} |')
        tmp=root/'BUILD_LOG.md.tmp'
        tmp.write_text('\n'.join(lines)+'\n',encoding='utf-8');os.replace(tmp,root/'BUILD_LOG.md')


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
