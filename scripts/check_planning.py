"""Isolated plan-execute-v2 Docker acceptance with fixed synthetic model messages.

No LLM/network provider calls, user folders, VM or live Compose stack are used.
Only UUID-labelled containers belonging to this check are cleaned. Injection of an
engine is an offline test fixture and is explicitly NOT Docker-isolation evidence.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import tempfile
import uuid
from urllib.parse import quote

from runtime.common import Fault
from runtime.docker_engine import Docker
from runtime.gateway import Gateway
from runtime.harness import Harness
from runtime.history import HistoryStore
from runtime.sandbox_manager import SandboxManager

SOURCE = Path(__file__).resolve().parents[1]
PLAN_CANARY = 'PLAN_CONTENT_MUST_NOT_ENTER_METADATA_TRACE'


def source_hashes():
    names = ('runtime/harness.py','runtime/harness_policy.py','runtime/planning.py',
             'runtime/file_tool.py','runtime/contracts.py','runtime/sandbox_manager.py',
             'runtime/docker_engine.py','runtime/history.py','runtime/gateway.py',
             'runtime/code_worker.py','sandbox.Dockerfile','scripts/check_planning.py')
    return {name:hashlib.sha256((SOURCE/name).read_bytes()).hexdigest() for name in names}


def call(name, arguments):
    return {'id':uuid.uuid4().hex,'type':'function',
            'function':{'name':name,'arguments':json.dumps(arguments)}}


class ControlledModel:
    """No dynamic candidate code; even forged mutations target only our folder."""
    def __init__(self):
        active=[{'id':'save','content':PLAN_CANARY,'status':'in_progress'}]
        complete=[{**active[0],'status':'completed'}]
        self.sequence = [
            [call('RunCommand',{'command':'printf forbidden > forbidden-shell.txt'}),
             call('WriteFile',{'path':'forbidden-early.txt','content':'forbidden'})],
            [call('ListFiles',{'path':'.'})],
            [call('SearchFiles',{'path':'.','pattern':'needle'})],
            [call('write_plan',{'revision':0,'items':active}),
             call('WriteFile',{'path':'forbidden-mixed.txt','content':'forbidden'})],
            [call('WriteFile',{'path':'output.txt','content':'accepted\n'})],
            [call('ReadFile',{'path':'output.txt'})],
            [call('write_plan',{'revision':1,'items':complete})],
            None]
        self.requests=[]

    def __call__(self,op,**args):
        if op!='complete' or set(args)!={'messages','tools'} or len(self.requests)>=len(self.sequence):
            raise Fault('model','Unexpected controlled acceptance request',502)
        self.requests.append([tool['function']['name'] for tool in args['tools']])
        tools=self.sequence[len(self.requests)-1]
        message={'role':'assistant','content':'Completed fixed acceptance work.' if tools is None else None}
        if tools is not None:message['tool_calls']=tools
        return {'v':0,'provider':'synthetic-controlled','model':'planning-v2-check-v1',
                'message':message,'usage':{'total_tokens':0}}


class ObservedEngine:
    def __init__(self,backend):
        self.backend=backend
        self.created=[]

    def __getattr__(self,name):
        return getattr(self.backend,name)

    def create(self,config):
        cid=self.backend.create(config)
        self.created.append({'id':cid,'config':config})
        observed=self.backend.request('GET','/containers/'+cid+'/json')
        self.created[-1]['observed']={'user':observed['Config']['User'],
            'labels':observed['Config'].get('Labels',{}),'host_config':{
                key:observed['HostConfig'].get(key) for key in
                ('NetworkMode','ReadonlyRootfs','CapDrop','SecurityOpt','Memory','PidsLimit')}}
        return cid


class SandboxBridge:
    def __init__(self,manager):
        self.manager=manager
        self.tools=[]

    def __call__(self,op,**args):
        if op in ('exec','start'):self.tools.append(args['tool'])
        return self.manager.dispatch({'v':0,'op':op,**args})

    def execute(self,*,on_event=None,**args):
        return self('exec',**args)


def command_succeeded(result):
    return (type(result.get('exit_code')) is int and result['exit_code']==0
            and result.get('error') is None and not result.get('truncated'))


def check(image='project-a-sandbox:cp1',*,engine=None):
    actual=engine is None
    backend=engine if engine is not None else Docker()
    observed=ObservedEngine(backend)
    instance='planning-check-'+uuid.uuid4().hex
    report={'backend':'docker' if actual else 'fixture_not_isolation_evidence',
            'instance':instance,'image_requested':image,'image_id':None,
            'policy':'plan-execute-v2','live_model_calls':0,'completed':False,'passed':False,
            'checks':[],'source_sha256':source_hashes(),
            'created_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    manager=harness=restarted=None
    temporary=tempfile.TemporaryDirectory(prefix='project-a-planning-check-')
    root=Path(temporary.name)

    def require(name,condition):
        report['checks'].append({'check':name,'passed':bool(condition)})
        if not condition:raise AssertionError(name)

    try:
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/@-]{0,255}',image):
            raise ValueError('Invalid sandbox image reference')
        require('acceptance caller is non-root',os.getuid()>0 and os.getgid()>0)
        backend.ping()
        image_id=backend.request('GET','/images/'+quote(image,safe='')+'/json')['Id']
        require('sandbox image resolved to immutable ID',bool(re.fullmatch(r'sha256:[0-9a-f]{64}',image_id)))
        report['image_id']=image_id
        folder=root/'project';folder.mkdir()
        (folder/'.git').mkdir();(folder/'.git/config').write_text('needle GIT_PRIVATE_CANARY\n')
        (folder/'input.txt').write_text('needle visible\n')
        (root/'outside.txt').write_text('needle OUTSIDE_CANARY\n')
        (folder/'outside-link').symlink_to(root/'outside.txt')
        os.link(root/'outside.txt',folder/'outside-hardlink')
        os.mkfifo(folder/'fifo')
        manager=SandboxManager(observed,root,root,image=image_id,uid=os.getuid(),gid=os.getgid(),
                               instance=instance,allow_local_rw=True)
        bridge=SandboxBridge(manager);model=ControlledModel()
        history_path=root/'archive.sqlite3'
        harness=Harness(bridge,model,root/'traces',policy='plan-execute-v2',run_timeout=60,
                        history=HistoryStore(history_path))
        sid=harness.create('fixed-acceptance','project','rw',owner='alice')['session_id']
        rid=harness.message(sid,'fixed-run','Create output.txt containing accepted and check it.')['run_id']
        worker=harness.session(sid)['current']['thread'];worker.join(55)
        if worker.is_alive():
            harness.cancel(sid);worker.join(5)
        require('controlled harness worker completed',not worker.is_alive())
        events=harness.session(sid)['events']
        finals=[event for event in events if event['type']=='result']
        require('exactly one successful terminal result',len(finals)==1 and finals[0]['outcome']=='success')
        require('no provider invoked; fixed synthetic responses only',len(model.requests)==8
                and all(event.get('provider')=='synthetic-controlled' for event in events if event['type']=='model'))
        forbidden={'RunCommand','WriteFile'}
        require('mutators not advertised before plan commit',all(not forbidden.intersection(names) for names in model.requests[:4]))
        rejected=[event for event in events if event['type']=='tool_result' and event['outcome']=='error']
        require('forged early and mixed-turn mutations rejected',len(rejected)==3
                and all(event.get('error_kind')=='validation' for event in rejected)
                and not any((folder/name).exists() for name in ('forbidden-shell.txt','forbidden-early.txt','forbidden-mixed.txt')))
        require('only workspace tools cross sandbox boundary',bridge.tools==['ListFiles','SearchFiles','WriteFile','ReadFile'])
        require('write_plan never creates a Docker command',len(observed.created)==4
                and all(item['config']['Cmd'][2]!='write_plan' for item in observed.created))
        results={event['tool']:event['result'] for event in events
                 if event['type']=='tool_result' and event['outcome']=='success' and event['tool']!='write_plan'}
        listed=json.loads(results['ListFiles']['stdout']);searched=json.loads(results['SearchFiles']['stdout'])
        require('real ListFiles excludes git, links and special entries',listed['entries']==[{'path':'input.txt','type':'file'}]
                and not listed['truncated'])
        require('real SearchFiles returns only allowed UTF8 content',len(searched['matches'])==1
                and searched['matches'][0]['path']=='input.txt' and searched['matches'][0]['text']=='needle visible'
                and not searched['truncated'])
        require('RW write visible to host and reread in sandbox',(folder/'output.txt').read_text()=='accepted\n'
                and results['ReadFile']['stdout']=='accepted\n')
        plan=harness.plan_get(sid,rid,owner='alice')['plan']
        require('durable plan revision and terminal state',plan['revision']==2 and plan['state']=='success'
                and [item['status'] for item in plan['items']]==['completed'])
        metadata=(root/'traces'/(sid+'.jsonl')).read_text()
        require('plan contents stripped from metadata trace',PLAN_CANARY not in metadata and 'plan_revision' in metadata)
        pending='pending-recovery-fixture'
        harness.plans.create('alice',sid,pending)
        harness.plans.replace('alice',sid,pending,0,[{'id':'never-run','content':'Do not execute after restart','status':'in_progress'}])
        harness.release(sid);harness.close();harness=None
        calls_before=len(bridge.tools);containers_before=len(observed.created)
        restarted=Harness(bridge,lambda *a,**kw:(_ for _ in ()).throw(AssertionError('restart executed model')),
                          root/'restart-traces',policy='plan-execute-v2',history=HistoryStore(history_path))
        gateway=Gateway(lambda op,**args:restarted.dispatch({'v':0,'op':op,**args}))
        body={'v':0,'op':'plan_get','session_id':sid,'run_id':rid}
        saved=gateway.dispatch_authenticated(body,'alice')['plan']
        try:
            gateway.dispatch_authenticated(body,'bob')
        except Fault as exc:
            denied=exc.status==403 and exc.kind=='auth'
        else:denied=False
        require('archived plan owner binding returns403 to Bob',denied and saved==plan)
        interrupted=restarted.plan_get(sid,pending,owner='alice')['plan']
        require('restart archives running plan without operations',interrupted['state']=='interrupted'
                and interrupted['revision']==1 and len(bridge.tools)==calls_before and len(observed.created)==containers_before)
        restarted.close();restarted=None
        manager.provision('readonly','project','ro')
        ro_list=manager.exec('readonly','list','ListFiles',{'path':'.'},5)
        ro_search=manager.exec('readonly','search','SearchFiles',{'path':'.','pattern':'needle'},5)
        require('read-only discovery succeeds in actual sandbox',command_succeeded(ro_list) and command_succeeded(ro_search)
                and any(item['path']=='output.txt' for item in json.loads(ro_list['stdout'])['entries'])
                and json.loads(ro_search['stdout'])['matches'][0]['path']=='input.txt')
        probe="import json,os,socket; print(json.dumps({'uid':os.getuid(),'gid':os.getgid(),'root_readonly':bool(os.statvfs('/').f_flag&os.ST_RDONLY),'interfaces':sorted(n for _,n in socket.if_nameindex()),'secrets':any(k in os.environ for k in ('LLM_API_KEY','INTERNAL_TOKEN','CLIENT_TOKEN'))}))"
        inspected=manager.exec('readonly','isolation','RunCommand',{'command':shlex.join(['python','-c',probe])},5)
        require('isolation probe command completed',command_succeeded(inspected))
        isolation=json.loads(inspected['stdout']);report['observed_isolation']=isolation
        require('actual non-root UID/GID and network/rootfs isolation',isolation=={
            'uid':os.getuid(),'gid':os.getgid(),'root_readonly':True,'interfaces':['lo'],'secrets':False})
        require('Docker inspection confirms restrictions on every command',all(
            item['observed']['user']==f'{os.getuid()}:{os.getgid()}'
            and item['observed']['labels'].get('project-a.instance')==instance
            and item['observed']['host_config']['NetworkMode']=='none'
            and item['observed']['host_config']['ReadonlyRootfs'] is True
            and 'ALL' in (item['observed']['host_config']['CapDrop'] or [])
            and any(value.startswith('no-new-privileges') for value in (item['observed']['host_config']['SecurityOpt'] or []))
            for item in observed.created))
        manager.release('readonly')
        report['model_calls']=len(model.requests)
        report['workspace_tool_calls']=bridge.tools
        report['plan']={'revision':plan['revision'],'state':plan['state'],'statuses':[item['status'] for item in plan['items']]}
        report['completed']=True
    except BaseException as exc:
        report['checks'].append({'check':'acceptance execution','passed':False,
                                 'error_type':type(exc).__name__,'error_kind':getattr(exc,'kind',None)})
    finally:
        for name,resource in (('restarted harness',restarted),('harness',harness),('sandbox manager',manager)):
            if resource is not None:
                try:resource.close()
                except BaseException as exc:
                    report['checks'].append({'check':name+' cleanup','passed':False,'error_type':type(exc).__name__})
        try:
            observed.cleanup(instance)
            filters=quote(json.dumps({'label':['project-a.instance='+instance]}))
            remaining=observed.request('GET','/containers/json?all=true&filters='+filters)
            report['checks'].append({'check':'only own UUID instance containers removed','passed':remaining==[]})
            report['containers_remaining']=len(remaining)
        except BaseException as exc:
            report['checks'].append({'check':'own instance cleanup verification','passed':False,'error_type':type(exc).__name__})
        report['containers_created']=len(observed.created)
        report['source_unchanged']=source_hashes()==report['source_sha256']
        report['checks'].append({'check':'acceptance source stayed fixed','passed':report['source_unchanged']})
        try:temporary.cleanup()
        except BaseException as exc:
            report['checks'].append({'check':'temporary workspace cleanup','passed':False,'error_type':type(exc).__name__})
        report['passed']=report['completed'] and all(record['passed'] for record in report['checks'])
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image',default='project-a-sandbox:cp1')
    parser.add_argument('--output',type=Path,default=Path('results/planning-docker.json'))
    args=parser.parse_args()
    report=check(args.image)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    for row in report['checks']:
        print(('PASS: ' if row['passed'] else 'FAIL: ')+row['check'],flush=True)
    print('Results: '+str(args.output),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
