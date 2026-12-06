"""Checker control-flow fixtures; these do not claim Docker/kernel isolation."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import unquote
from unittest.mock import patch

from runtime.common import Fault
from scripts.check_planning import check,command_succeeded,main
from tests.support import FixtureProcessEngine


class CheckerFixture(FixtureProcessEngine):
    def __init__(self,*,fake_probe=True,fail_create=False,fail_cleanup=False):
        super().__init__()
        self.fake_probe,self.fail_create,self.fail_cleanup=fake_probe,fail_create,fail_cleanup
        self.cleanup_scopes=[]
        self.list_scopes=[]

    def create(self,config):
        if self.fail_create:
            raise Fault('sandbox','injected create failure',503)
        return super().create(config)

    def request(self,method,path):
        if path.startswith('/images/'):
            return {'Id':'sha256:'+'f'*64}
        if path.startswith('/containers/json?'):
            query=path.split('filters=',1)[1]
            labels=json.loads(unquote(query))['label']
            self.list_scopes.append(labels)
            return [{'Id':cid} for cid,row in self.containers.items()
                    if all(row['config'].get('Labels',{}).get(label.split('=',1)[0])==label.split('=',1)[1]
                           for label in labels)]
        if path.startswith('/containers/') and path.endswith('/json'):
            row=self.containers[path.split('/')[2]]['config']
            return {'Config':{'User':row['User'],'Labels':row['Labels']},'HostConfig':row['HostConfig']}
        raise AssertionError('Unexpected fixture request')

    def logs(self,cid):
        original=super().logs(cid)
        cmd=self.containers[cid]['config']['Cmd']
        if self.fake_probe and cmd[:2]==['/bin/sh','-lc'] and 'root_readonly' in cmd[2]:
            # Deliberately synthetic probe, labelled fixture_not_isolation_evidence
            # by check(). Real acceptance never uses this injected engine.
            original['stdout']=json.dumps({'uid':os.getuid(),'gid':os.getgid(),
                                           'root_readonly':True,'interfaces':['lo'],'secrets':False})
        return original

    def cleanup(self,instance):
        self.cleanup_scopes.append(instance)
        if self.fail_cleanup and instance:
            raise Fault('sandbox','injected cleanup refusal',503)
        for cid,row in list(self.containers.items()):
            if row['config'].get('Labels',{}).get('project-a.instance')==instance:
                self.remove(cid)

    def dispose(self):
        self.fail_cleanup=False
        for cid in list(self.containers):self.remove(cid)
        self.temp.cleanup()


class PlanningAcceptanceTests(unittest.TestCase):
    def test_controlled_workflow_checks_plan_archive_and_cleans_only_own_resources(self):
        backend=CheckerFixture()
        backend.containers['foreign']={'config':{'Labels':{'project-a.instance':'other-project'}},'process':None}
        try:
            report=check('fixture:test',engine=backend)
            self.assertTrue(report['passed'],report)
            self.assertEqual(report['backend'],'fixture_not_isolation_evidence')
            self.assertEqual(report['live_model_calls'],0)
            self.assertEqual(report['model_calls'],8)
            self.assertEqual(report['workspace_tool_calls'],['ListFiles','SearchFiles','WriteFile','ReadFile'])
            self.assertEqual(report['plan'],{'revision':2,'state':'success','statuses':['completed']})
            self.assertEqual(report['containers_remaining'],0)
            self.assertEqual(set(backend.containers),{'foreign'})
            self.assertTrue(all(scope==report['instance'] for scope in backend.cleanup_scopes))
            self.assertTrue(all(labels==['project-a.instance='+report['instance']] for labels in backend.list_scopes))
        finally:backend.dispose()

    def test_real_probe_failure_is_not_mislabeled_as_pass_and_cleanup_still_runs(self):
        backend=CheckerFixture(fake_probe=False)
        try:
            report=check('fixture:test',engine=backend)
            self.assertFalse(report['passed'])
            self.assertFalse(report['completed'])
            self.assertTrue(any(not row['passed'] for row in report['checks']))
            self.assertEqual(report['containers_remaining'],0)
            self.assertEqual(backend.containers,{})
        finally:backend.dispose()

    def test_executor_failure_does_not_masquerade_as_a_policy_or_isolation_pass(self):
        backend=CheckerFixture(fail_create=True)
        try:
            report=check('fixture:test',engine=backend)
            self.assertFalse(report['passed'])
            self.assertFalse(report['completed'])
            terminal=next(row for row in report['checks'] if row['check']=='exactly one successful terminal result')
            self.assertFalse(terminal['passed'])
            self.assertTrue(backend.cleanup_scopes)
            self.assertEqual(report['containers_remaining'],0)
        finally:backend.dispose()

    def test_cleanup_failure_overrides_successful_work_and_cli_exits_nonzero(self):
        backend=CheckerFixture(fail_cleanup=True)
        try:
            report=check('fixture:test',engine=backend)
            self.assertTrue(report['completed'])
            self.assertFalse(report['passed'])
            self.assertTrue(any(not row['passed'] and 'cleanup' in row['check'] for row in report['checks']))
            with tempfile.TemporaryDirectory() as tmp:
                output=Path(tmp)/'report.json'
                with patch('sys.argv',['check_planning','--output',str(output)]), \
                        patch('scripts.check_planning.check',return_value=report),redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:main()
                self.assertEqual(caught.exception.code,1)
                self.assertFalse(json.loads(output.read_text())['passed'])
        finally:backend.dispose()

    def test_probe_success_requires_executor_success_not_just_stdout(self):
        self.assertTrue(command_succeeded({'exit_code':0,'error':None,'truncated':False}))
        for row in ({'exit_code':None,'error':None}, {'exit_code':True,'error':None},
                    {'exit_code':0,'error':{'kind':'sandbox'}}, {'exit_code':0,'error':None,'truncated':True},
                    {'exit_code':1,'error':None}):
            with self.subTest(row=row):self.assertFalse(command_succeeded(row))


if __name__=='__main__':unittest.main()
