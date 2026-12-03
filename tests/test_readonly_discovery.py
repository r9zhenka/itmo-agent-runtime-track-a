"""Bounded read-only discovery fixtures; no network or untrusted code execution."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from runtime.file_tool import (execute, MAX_DEPTH, MAX_ENTRIES, MAX_FILES,
                               MAX_MATCHES, MAX_OUTPUT_BYTES)
from runtime.sandbox_manager import SandboxManager
from tests.support import FixtureProcessEngine, server
from runtime.common import Remote


class ReadOnlyDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name)
        self.root = self.parent/'workspace'
        self.root.mkdir()

    def call(self, tool, **args):
        output = io.StringIO()
        with redirect_stdout(output):
            execute(tool,args,self.root)
        raw = output.getvalue()
        self.assertLessEqual(len(raw.encode()),MAX_OUTPUT_BYTES)
        return json.loads(raw)

    def test_list_is_immediate_sorted_relative_and_never_changes_files(self):
        (self.root/'src').mkdir()
        (self.root/'src'/'main.py').write_text('literal needle\n')
        (self.root/'z.txt').write_text('last')
        (self.root/'a.txt').write_text('first')
        result = self.call('ListFiles',path='.')
        self.assertEqual(result['entries'],[{'path':'a.txt','type':'file'},
                                           {'path':'src','type':'directory'}, {'path':'z.txt','type':'file'}])
        self.assertFalse(result['truncated'])
        nested = self.call('ListFiles',path='src')
        self.assertEqual(nested['entries'],[{'path':'src/main.py','type':'file'}])
        self.assertEqual((self.root/'src'/'main.py').read_text(),'literal needle\n')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),['a.txt','src','z.txt'])

    def test_git_links_special_and_hardlinked_files_are_not_exposed(self):
        (self.root/'.git').mkdir()
        (self.root/'.git'/'private').write_text('SECRET')
        outside = self.parent/'outside'
        outside.mkdir()
        (outside/'private').write_text('SECRET')
        (self.root/'link-dir').symlink_to(outside,target_is_directory=True)
        (self.root/'link-file').symlink_to(outside/'private')
        os.link(outside/'private',self.root/'hardlink')
        os.mkfifo(self.root/'fifo')
        (self.root/'safe.txt').write_text('visible')
        self.assertEqual(self.call('ListFiles',path='.')['entries'],[{'path':'safe.txt','type':'file'}])
        searched = self.call('SearchFiles',path='.',pattern='SECRET')
        self.assertEqual(searched['matches'],[])
        self.assertEqual(searched['files_scanned'],1)
        self.assertFalse(searched['truncated'])

    def test_escape_git_symlink_components_and_root_symlinks_fail_closed(self):
        (self.root/'src').mkdir()
        (self.root/'src'/'link').symlink_to(self.parent,target_is_directory=True)
        for path in ('../outside','/etc','src/../../outside','.git','src/.git','src/link'):
            for tool,args in (('ListFiles',{}),('SearchFiles',{'pattern':'secret'})):
                with self.subTest(path=path,tool=tool),self.assertRaises((ValueError,OSError)):
                    self.call(tool,path=path,**args)
        link = self.parent/'workspace-link'
        link.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(OSError),redirect_stdout(io.StringIO()):
            execute('ListFiles',{'path':'.'},link)

    def test_search_is_literal_utf8_and_one_result_per_matching_line(self):
        (self.root/'src').mkdir()
        (self.root/'src'/'readme.txt').write_text('first\nneedle a.*[x] needle a.*[x]\nПривет a.*[x]\nregex aaax\n')
        result = self.call('SearchFiles',path='src',pattern='a.*[x]')
        self.assertEqual([(m['path'],m['line']) for m in result['matches']],
                         [('src/readme.txt',2),('src/readme.txt',3)])
        self.assertEqual(result['matches'][1]['text'],'Привет a.*[x]')
        self.assertTrue(all(not match['text_truncated'] for match in result['matches']))
        self.assertFalse(result['truncated'])
        multi = self.call('SearchFiles',path='src',pattern='first\nneedle')
        self.assertEqual(multi['matches'][0]['line'],1)
        self.assertIn('first\nneedle',multi['matches'][0]['text'])
        (self.root/'src'/'overlap.txt').write_text('a\na\na')
        overlapping=self.call('SearchFiles',path='src',pattern='a\na')
        self.assertEqual([match['line'] for match in overlapping['matches']],[1,2])

    def test_invalid_arguments_and_unknown_tools_are_rejected(self):
        for tool,args in (('ListFiles',{}),('ListFiles',{'path':'.','extra':True}),
                          ('SearchFiles',{'path':'.','pattern':''}),
                          ('SearchFiles',{'path':'.','pattern':'x'*201}),
                          ('SearchFiles',{'path':'.','pattern':False}),
                          ('SearchFiles',{'path':'.','pattern':'x','command':'id'}),
                          ('ListFiles',{'path':'x'*4097}),('OtherTool',{'path':'x'})):
            with self.subTest(tool=tool,args=args),self.assertRaises((ValueError,TypeError)):
                self.call(tool,**args)

    def test_large_and_non_utf8_files_signal_incomplete_search(self):
        (self.root/'large.txt').write_text('needle'+'x'*65536)
        (self.root/'binary.txt').write_bytes(b'needle\xff')
        (self.root/'valid.txt').write_text('needle')
        result = self.call('SearchFiles',path='.',pattern='needle')
        self.assertEqual([m['path'] for m in result['matches']],['valid.txt'])
        self.assertTrue(result['truncated'])
        self.assertEqual(result['files_scanned'],2)  # UTF8 failure consumed one read.

    def test_file_match_depth_and_entry_limits_are_real_bounds(self):
        self.assertEqual((MAX_FILES,MAX_MATCHES,MAX_DEPTH,MAX_ENTRIES),(128,200,8,4096))
        for index in range(129):
            (self.root/f'{index:04d}.txt').write_text('needle')
        result = self.call('SearchFiles',path='.',pattern='needle')
        self.assertEqual(result['files_scanned'],128)
        self.assertEqual(len(result['matches']),128)
        self.assertTrue(result['truncated'])
        for file in self.root.iterdir():file.unlink()
        (self.root/'lines.txt').write_text('needle\n'*201)
        result = self.call('SearchFiles',path='.',pattern='needle')
        self.assertEqual(len(result['matches']),200)
        self.assertTrue(result['truncated'])
        (self.root/'lines.txt').unlink()
        directory=self.root
        for level in range(8):
            if level==7:(directory/'allowed.txt').write_text('needle')
            directory=directory/('d'+str(level));directory.mkdir()
        (directory/'too-deep.txt').write_text('needle')
        result = self.call('SearchFiles',path='.',pattern='needle')
        self.assertEqual(len(result['matches']),1)
        self.assertTrue(result['matches'][0]['path'].endswith('allowed.txt'))
        self.assertTrue(result['truncated'])
        # Small injected scan bound exercises global accounting across subdirs;
        # defaults are asserted above without creating thousands of test files.
        with patch('runtime.file_tool.MAX_ENTRIES',3):
            result = self.call('SearchFiles',path='.',pattern='needle')
        self.assertEqual(result['entries_scanned'],3)
        self.assertTrue(result['truncated'])

    def test_serialized_output_and_long_line_excerpts_are_bounded(self):
        line='Ж'*10000+'needle'+'Ж'*10000
        (self.root/'long.txt').write_text(line)
        result = self.call('SearchFiles',path='.',pattern='needle')
        match=result['matches'][0]
        self.assertIn('needle',match['text'])
        self.assertLessEqual(len(match['text']),512)
        self.assertTrue(match['text_truncated'])
        self.assertFalse(result['truncated'])  # Search complete; excerpt is clipped.
        (self.root/'long.txt').write_text(('needle'+'Ж'*1000+'\n')*30)
        result = self.call('SearchFiles',path='.',pattern='needle')
        self.assertLess(len(result['matches']),30)
        self.assertTrue(result['truncated'])
        for index in range(160):
            (self.root/(f'{index:03d}-'+'a'*220)).write_text('')
        result = self.call('ListFiles',path='.')
        self.assertLess(len(result['entries']),161)
        self.assertTrue(result['truncated'])

    def test_final_metadata_growth_cannot_overflow_stdout_budget(self):
        (self.root/'000.txt').write_text('needle'+'x'*80)
        output=io.StringIO()
        with redirect_stdout(output):
            execute('SearchFiles',{'path':'.','pattern':'needle'},self.root)
        limit=len(output.getvalue().encode())+2
        for index in range(99):
            (self.root/f'z{index:03}.txt').write_text('no match')
        output=io.StringIO()
        with patch('runtime.file_tool.MAX_OUTPUT_BYTES',limit),redirect_stdout(output):
            execute('SearchFiles',{'path':'.','pattern':'needle'},self.root)
        self.assertLessEqual(len(output.getvalue().encode()),limit)
        result=json.loads(output.getvalue())
        self.assertTrue(result['truncated'])
        self.assertEqual(result['files_scanned'],100)

    def test_swap_to_symlink_between_stat_and_open_cannot_read_outside(self):
        outside=self.parent/'private';outside.write_text('SECRET')
        selected=self.root/'safe.txt';selected.write_text('not secret')
        original=os.open
        swapped=[]
        def open_with_race(path,*args,**kwargs):
            if path=='safe.txt' and kwargs.get('dir_fd') is not None and not swapped:
                selected.unlink();selected.symlink_to(outside);swapped.append(True)
            return original(path,*args,**kwargs)
        with patch('runtime.file_tool.os.open',side_effect=open_with_race):
            result=self.call('SearchFiles',path='.',pattern='SECRET')
        self.assertEqual(result['matches'],[])
        self.assertTrue(swapped)

    def test_directory_descriptors_are_closed_on_success_and_failures(self):
        before=len(list(Path('/proc/self/fd').iterdir()))
        (self.root/'a.txt').write_text('needle')
        for _ in range(25):
            self.call('ListFiles',path='.')
            self.call('SearchFiles',path='.',pattern='needle')
            with self.assertRaises(OSError):self.call('ListFiles',path='missing/child')
        after=len(list(Path('/proc/self/fd').iterdir()))
        self.assertEqual(before,after)

    def test_existing_production_dispatch_uses_file_tool_without_shell(self):
        engine=FixtureProcessEngine()
        manager=SandboxManager(engine,self.root,self.root,allow_local_rw=True)
        try:
            folder=self.root/'project';folder.mkdir()
            (folder/'a.py').write_text('literal needle\n')
            manager.provision('sid','project','ro')
            with server(manager) as url:
                rpc=Remote(url,'internal')
                for index,(tool,args) in enumerate((('ListFiles',{'path':'.'}),
                                                    ('SearchFiles',{'path':'.','pattern':'needle'}))):
                    result=rpc('exec',session_id='sid',operation_id=str(index),tool=tool,arguments=args,timeout_s=5)
                    self.assertIsNone(result['error'])
                    parsed=json.loads(result['stdout'])
                    self.assertFalse(parsed['truncated'])
                    config=engine.created[-1]
                    self.assertEqual(config['Cmd'][:3],['python','/opt/file_tool.py',tool])
                    self.assertTrue(config['HostConfig']['Mounts'][0]['ReadOnly'])
                    self.assertEqual(config['HostConfig']['NetworkMode'],'none')
        finally:
            manager.close();engine.close()


if __name__=='__main__':unittest.main()
