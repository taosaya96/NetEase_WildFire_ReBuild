"""Local regression tests. No GUI, archive writes, or network access."""
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[2]
KIT = BASE / 'WildFire.RestoreKit'
DATA = KIT / 'data'


def module():
    spec = importlib.util.spec_from_file_location('kit_deploy', KIT/'tools/deploy.py')
    deploy = importlib.util.module_from_spec(spec)
    with patch.object(sys, 'path', list(sys.path)):
        spec.loader.exec_module(deploy)
    return deploy


deploy = module()


class KitTests(unittest.TestCase):
    def test_complete_layout(self):
        plan = deploy.recipe()
        self.assertEqual(plan['stats']['total'], len(plan['files']))
        self.assertEqual(plan['stats']['files'], sum(r[0].startswith('res/') for r in plan['files']))
        self.assertEqual(plan['stats']['original'], sum(len(r) == 5 for r in plan['files']))
        self.assertEqual(plan['stats']['packages'], len(plan['packages']))
        self.assertEqual({r[3] for r in plan['files'] if len(r) == 5}, set(plan['packages']))
        self.assertEqual(plan['stats']['size'], sum(r[1] for r in plan['files']))
        self.assertTrue(all(not r[0].lower().endswith(('.bag','.record','.o','.pyc','.anca'))
                            for r in plan['files']))
        with ZipFile(DATA/'changes.zip') as z:
            self.assertEqual(set(z.namelist()), {r[2] for r in plan['files'] if len(r) == 3})
            for digest in z.namelist():
                self.assertEqual(digest, deploy.sha(z.read(digest)))

    def test_bootstrap_integrity(self):
        for item in json.loads((DATA / 'checksums.json').read_bytes()):
            self.assertEqual(deploy.file_hash(KIT / item['file']), item['sha256'])
        for item in json.loads((DATA / 'environment.json').read_bytes()):
            if item['role'] == 'git':
                continue
            path = KIT / 'packages' / item['file']
            self.assertEqual(path.stat().st_size, item['size'])
            self.assertEqual(deploy.file_hash(path), item['sha256'])
            self.assertTrue(item['url'].startswith('https://'))

    def test_reject_traversal_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(deploy, 'DATA', Path(tmp)):
            for names in (('../relative',), ('C:/root',), ('res/a','res/A'), ('res/x.',)):
                meta = dict(packages={}, stats={'total':len(names)})
                plan = dict(meta, format=1, files=[[n,0,''] for n in names])
                (Path(tmp)/'layout.json.gz').write_bytes(gzip.compress(json.dumps(plan).encode()))
                (Path(tmp)/'inputs.json').write_text(json.dumps(meta), 'utf8')
                with self.assertRaises(ValueError):
                    deploy.recipe()

    def test_resume_never_overwrites_edits(self):
        source = b'original'
        overlay = b'repaired'
        plan = {'files':[['res/sample.xml',len(source),deploy.sha(source),'source.bag',1],
                         ['res/scripts/f.py',len(overlay),deploy.sha(overlay)]]}
        class SampleBag:
            def read(self, key):
                self.key = key
                return source
        with tempfile.TemporaryDirectory() as tmp, patch.object(deploy,'DATA',Path(tmp)):
            with ZipFile(Path(tmp)/'changes.zip','w') as z:
                z.writestr(deploy.sha(overlay),overlay)
            stage = Path(tmp)/'stage'
            bags = {'source.bag':SampleBag()}
            self.assertEqual(0,deploy.materialize(stage,plan,bags,False))
            self.assertEqual(2,deploy.materialize(stage,plan,bags,True))
            self.assertEqual((stage/'res/sample.xml').read_bytes(),source)
            self.assertEqual((stage/'res/scripts/f.py').read_bytes(),overlay)
            (stage/'res/sample.xml').write_bytes(b'modified')
            with self.assertRaisesRegex(ValueError, 'contains edits'):
                deploy.materialize(stage,plan,bags,True)
            self.assertEqual((stage/'res/sample.xml').read_bytes(),b'modified')

    def test_mismatched_original_stops_before_publishing(self):
        class Wrong:
            def read(self,key):
                return b'wrong'
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)/'stage'
            plan = {'files':[['res/client.xml',5,deploy.sha(b'right'),'sample.bag',5]]}
            with self.assertRaisesRegex(ValueError, 'Original version differs'):
                deploy.materialize(stage, plan, {'sample.bag':Wrong()},False)
            self.assertFalse((stage/'res/client.xml').exists())

    def test_canonicalize_only_proven_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/'res').mkdir()
            rows = []
            for name, text in [('a', b'a\n'), ('b', b'b\n')]:
                (base/'res'/name).write_bytes(text)
                rows.append(['res/'+name,3,deploy.sha(b'a\r\n')])
            with ZipFile(base/'changes.zip','w') as z:
                z.writestr(deploy.sha(b'old'), b'old')
            rows.extend([['res/wf_x9_flat.fxo',3,deploy.sha(b'old')],['res/a.fxo',3,deploy.sha(b'old')]])
            stats = deploy.rebuild.canonicalize(base,{'files':rows},base)
            self.assertEqual(stats,{'line_endings':1,'stock_shader_cache':1})
            self.assertEqual((base/'res/a').read_bytes(),b'a\r\n')
            self.assertEqual((base/'res/b').read_bytes(),b'b\n')
            self.assertEqual((base/'res/a.fxo').read_bytes(),b'old')
            self.assertFalse((base/'res/wf_x9_flat.fxo').exists())

    @unittest.skipUnless(sys.platform == 'win32','Windows PowerShell')
    def test_incomplete_input_fails_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res = root/'client/res'
            res.mkdir(parents=True)
            (res/'entities.bag').write_bytes(b'bad input')
            call = ['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(KIT/'Restore.ps1'),
                    '-Root', str(root), '-Output', str(root/'output'), '-Offline','-CheckOnly']
            proc = subprocess.run(call,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn(b'gui.bag',proc.stdout)
            self.assertEqual([p.name for p in root.iterdir()],['client'])
            self.assertEqual((res/'entities.bag').read_bytes(),b'bad input')


if __name__ == '__main__':
    unittest.main()
