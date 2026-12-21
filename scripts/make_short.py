#!/usr/bin/env python3
"""spec -> preflight -> staged render -> blocking gates -> atomic delivery."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

from quality import QualityError, append_log, now, sha256, validate_spec, verify_video


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec')
    parser.add_argument('--preview',help='comma separated output seconds; preview never publishes a video')
    args=parser.parse_args()
    started=time.monotonic(); build_id=uuid.uuid4().hex
    spec_path=Path(args.spec).resolve()
    # Invalid JSON still gets a failure record in the default work directory.
    spec={}; root=Path('work').resolve(); run_dir=None; delivered=False
    record={'schema_version':1,'build_id':build_id,'at':now(),'spec':str(spec_path),'status':'started'}
    try:
        spec=json.loads(spec_path.read_text(encoding='utf-8'))
        if not isinstance(spec,dict): raise QualityError('spec must be an object')
        root=Path(spec.get('work_dir','work')).resolve()
        run_dir=root/'builds'/build_id;run_dir.mkdir(parents=True)
        spec['media_dir']=str(Path(spec.get('media_dir','.')).resolve())
        output=Path(spec['output']).resolve()
        record.update({'output':str(output),'spec_sha256':sha256(spec_path),'build_dir':str(run_dir)})
        append_log(root,record)
        (run_dir/'spec.json').write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding='utf-8')
        preflight=validate_spec(spec)
        (run_dir/'preflight.json').write_text(json.dumps(preflight,ensure_ascii=False,indent=2),encoding='utf-8')
        record['source_fingerprints']=preflight['source_fingerprints']
        render_spec=dict(spec,output=str(run_dir/'candidate.mp4'),work_dir=str(run_dir/'render'),
                         media_cache_dir=str(root/'media'))
        (run_dir/'render-spec.json').write_text(json.dumps(render_spec,ensure_ascii=False,indent=2),encoding='utf-8')
        cmd=[sys.executable,str(Path(__file__).with_name('_render_short.py')),str(run_dir/'render-spec.json')]
        if args.preview: cmd+=['--preview',args.preview]
        with open(run_dir/'renderer.log','w',encoding='utf-8') as log:
            result=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode: raise QualityError(f'renderer exited {result.returncode}; see {run_dir / "renderer.log"}')
        if args.preview:
            record['status']='preview'
            print(f'Preview frames: {run_dir / "render"}')
            return 0
        candidate=run_dir/'candidate.mp4'
        verification=verify_video(candidate,spec,preflight)
        (run_dir/'verification.json').write_text(json.dumps(verification,ensure_ascii=False,indent=2),encoding='utf-8')
        if not verification['passed']:
            failed=[c['name'] for c in verification['checks'] if not c['passed']]
            raise QualityError('blocked by gates: '+', '.join(failed)+f'; see {run_dir / "verification.json"}')
        digest=sha256(candidate)
        output.parent.mkdir(parents=True,exist_ok=True)
        staging=output.with_name('.'+output.stem+'.'+build_id+'.pending.mp4')
        try:
            shutil.copy2(candidate,staging)
            if sha256(staging)!=digest: raise QualityError('delivery copy differs from verified render')
            os.replace(staging,output)
        finally:
            if staging.exists(): staging.unlink()
        delivered=True
        record.update(status='passed',output_sha256=digest,verification=str(run_dir/'verification.json'),
                      visual_review_required=True,elapsed_s=round(time.monotonic()-started,3))
        print(f'Gates passed: {output}\nReport: {run_dir / "verification.json"}\nVisual/audio review is still required.')
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,KeyboardInterrupt) as e:
        record.update(status='delivery_error' if delivered else 'blocked',error=str(e) or type(e).__name__)
        if run_dir:
            (run_dir/'failure.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
        print('BLOCKED: '+record['error'],file=sys.stderr)
        return 1
    finally:
        record['elapsed_s']=round(time.monotonic()-started,3)
        append_log(root,record)


if __name__=='__main__':
    sys.exit(main())
