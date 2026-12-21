import contextlib
import copy
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
import make_short
import prep_media
from quality import QualityError, probe, sha256, validate_spec, verify_video


def spec(root):
    return {'output':str(root/'final.mp4'),'media_dir':str(root),'work_dir':str(root/'build-work'),
            'segments':[{'file':'source.mp4','in':0,'out':2,'kind':'box','fade':0.3},
                        {'file':'source.mp4','in':2,'out':4,'kind':'box','fade':0.5},
                        {'kind':'card','dur':2}],
            'subs':[{'seg':0,'in':0.1,'out':1.7,'zh':'測試字幕','en':'Test captions'}],
            'titles':[{'style':'CREDIT','at':'S2','until':'END','text':'Synthetic test source','mv':220}],
            'sources':[{'file':'source.mp4','url':'generated://testsrc2','credit':'Synthetic test source','license':'Generated test fixture'}]}


def ff(*args):
    subprocess.run(['ffmpeg','-y','-v','error',*map(str,args)],capture_output=True,check=True)


class SpecTests(unittest.TestCase):
    def setUp(self): self.s=spec(Path('/unused'))
    def test_valid(self): self.assertAlmostEqual(validate_spec(self.s,False)['expected_duration_s'],5.2)
    def reject(self,text):
        with self.assertRaisesRegex(QualityError,text):validate_spec(self.s,False)
    def test_short_caption(self):self.s['subs'][0]['out']=0.2;self.reject('below minimum')
    def test_fast_caption(self):self.s['subs'][0]['zh']='長'*40;self.reject('reading speed')
    def test_caption_lines(self):self.s['subs'][0]['zh']='字\\N'*4+'字';self.reject('line count')
    def test_overlap(self):self.s['subs'].append(dict(self.s['subs'][0]));self.reject('overlap')
    def test_outside_source(self):self.s['subs'][0]['out']=3;self.reject('outside source')
    def test_missing_english(self):del self.s['subs'][0]['en'];self.reject('missing en')
    def test_nan(self):self.s['segments'][0]['out']=float('nan');self.reject('finite')
    def test_missing_sources(self):self.s['sources']=[];self.reject('no source')
    def test_missing_credit(self):self.s['titles']=[];self.reject('CREDIT')
    def test_undocumented_override(self):self.s['quality']={'min_caption_s':0.1};self.reject('written why')
    def test_documented_override(self):
        self.s['quality']={'target_lufs':-16,'why':'explicit delivery target'}
        self.assertEqual(validate_spec(self.s,False)['policy']['target_lufs'],-16)
    def test_bundled_examples_pass_preflight(self):
        for path in (SCRIPTS.parent/'examples').glob('*.json'):
            with self.subTest(path=path.name):validate_spec(json.loads(path.read_text()),False)
    def test_wrong_container_type(self):self.s['subs']={};self.reject('must be lists')


class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name)
        ff('-f','lavfi','-i','testsrc2=s=640x360:r=30:d=5','-f','lavfi','-i',
           'sine=frequency=440:sample_rate=48000:duration=5','-c:v','libx264','-preset','ultrafast',
           '-pix_fmt','yuv420p','-c:a','aac','-shortest',cls.root/'source.mp4')
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root_case=Path(self.temp.name)
        shutil.copy2(self.root/'source.mp4',self.root_case/'source.mp4')
        self.s=spec(self.root_case)
    def tearDown(self):self.temp.cleanup()
    def invoke(self):
        p=self.root_case/'spec.json';p.write_text(json.dumps(self.s))
        with mock.patch.object(sys,'argv',['make_short',str(p)]),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return make_short.main()
    def test_same_filename_cache_and_reuse(self):
        paths=[]
        for color in ('red','blue'):
            src=self.root_case/color/'clip.mp4';src.parent.mkdir()
            ff('-f','lavfi','-i',f'color=c={color}:s=320x180:r=30:d=1','-c:v','libx264',src)
            paths.append(prep_media.prepare(str(src),str(self.root_case/'cache'),False))
        self.assertNotEqual(paths[0],paths[1]);self.assertNotEqual(sha256(paths[0]),sha256(paths[1]))
        before=Path(paths[0]).stat().st_mtime_ns
        self.assertEqual(prep_media.prepare(str(self.root_case/'red/clip.mp4'),str(self.root_case/'cache'),False),paths[0])
        self.assertEqual(Path(paths[0]).stat().st_mtime_ns,before)
        Path(paths[0]).with_suffix('.prep.json').write_text('interrupted metadata')
        self.assertEqual(prep_media.prepare(str(self.root_case/'red/clip.mp4'),str(self.root_case/'cache'),False),paths[0])
    def test_prep_cli_failure_status(self):
        r=subprocess.run([sys.executable,str(SCRIPTS/'prep_media.py'),str(self.root_case/'absent.mp4'),'--check'],capture_output=True)
        self.assertEqual(r.returncode,1)
    def test_source_duration(self):
        self.s['segments'][1]['out']=50
        with self.assertRaisesRegex(QualityError,'source duration'):validate_spec(self.s)
    def test_invalid_frame_rate_is_a_gate_failure(self):
        preflight=validate_spec(self.s)
        info=probe(self.root_case/'source.mp4')
        next(s for s in info['streams'] if s['codec_type']=='video')['avg_frame_rate']='0/0'
        with mock.patch('quality.probe',return_value=info):
            result=verify_video(self.root_case/'source.mp4',self.s,preflight)
        self.assertFalse(result['passed'])
        self.assertTrue(any(c['name']=='inspection' and not c['passed'] for c in result['checks']))
    def test_prepared_media_reused_across_builds(self):
        # yuv444p forces preparation; two independent builds must share only
        # the prepared media cache, not subtitles/music/candidate files.
        ff('-i',self.root/'source.mp4','-c:v','libx264','-preset','ultrafast',
           '-pix_fmt','yuv444p','-c:a','copy',self.root_case/'source.mp4')
        self.assertEqual(self.invoke(),0)
        cache=self.root_case/'build-work/media'
        prepared=list(cache.glob('*.mp4'));self.assertEqual(len(prepared),1)
        before=prepared[0].stat().st_mtime_ns
        self.assertEqual(self.invoke(),0)
        self.assertEqual(prepared[0].stat().st_mtime_ns,before)
        log=[json.loads(x) for x in (self.root_case/'build-work/build_log.jsonl').read_text().splitlines()]
        passed=[x for x in log if x['status']=='passed']
        self.assertEqual(len(passed),2);self.assertNotEqual(passed[0]['build_dir'],passed[1]['build_dir'])
    def test_normal_delivery_and_log(self):
        self.assertEqual(self.invoke(),0)
        out=Path(self.s['output']);self.assertTrue(out.exists())
        log=[json.loads(x) for x in (self.root_case/'build-work/build_log.jsonl').read_text().splitlines()]
        self.assertEqual([r['status'] for r in log],['started','passed'])
        self.assertEqual(log[-1]['output_sha256'],sha256(out))
        report=json.loads(Path(log[-1]['verification']).read_text());self.assertTrue(report['passed'])
        self.assertTrue(report['visual_review_required'])
    def test_preflight_failure_preserves_previous_output(self):
        final=Path(self.s['output']);final.write_bytes(b'previous verified release')
        self.s['subs'][0]['out']=0.2
        self.assertEqual(self.invoke(),1);self.assertEqual(final.read_bytes(),b'previous verified release')
        log=[json.loads(x) for x in (self.root_case/'build-work/build_log.jsonl').read_text().splitlines()]
        self.assertEqual(log[-1]['status'],'blocked')
    def test_requested_loudness_is_applied(self):
        self.s['quality']={'target_lufs':-20,'why':'explicit quieter delivery request'}
        self.assertEqual(self.invoke(),0)
        log=[json.loads(x) for x in (self.root_case/'build-work/build_log.jsonl').read_text().splitlines()]
        report=json.loads(Path(log[-1]['verification']).read_text())
        loud=next(c for c in report['checks'] if c['name']=='loudness')
        self.assertTrue(loud['passed']);self.assertLess(float(loud['detail']['integrated_lufs']),-17)
    def test_render_fault_is_blocked(self):
        # Inject a real wrong-size/wrong-duration candidate; keep the real verifier.
        final=Path(self.s['output']);final.write_bytes(b'previous verified release')
        def corrupted(path,s,preflight):
            shutil.copy2(self.root_case/'source.mp4',path)
            return verify_video(path,s,preflight)
        with mock.patch.object(make_short,'verify_video',side_effect=corrupted):
            self.assertEqual(self.invoke(),1)
        self.assertEqual(final.read_bytes(),b'previous verified release')
        log=[json.loads(x) for x in (self.root_case/'build-work/build_log.jsonl').read_text().splitlines()]
        self.assertEqual(log[-1]['status'],'blocked')
        run=Path(log[-1]['build_dir']);report=json.loads((run/'verification.json').read_text())
        self.assertFalse(report['passed']);self.assertFalse(next(x for x in report['checks'] if x['name']=='video_format')['passed'])
    def test_source_mutation_is_detected(self):
        preflight=validate_spec(self.s)
        with open(self.root_case/'source.mp4','ab') as f:f.write(b'changed')
        result=verify_video(self.root_case/'source.mp4',self.s,preflight)
        self.assertFalse(next(c for c in result['checks'] if c['name']=='source_unchanged')['passed'])


if __name__=='__main__':unittest.main()
