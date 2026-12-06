"""Use the project's actual Harness with an already mounted remote workspace.

The benchmark controller is trusted administration code. It borrows exactly one
session provisioned by RemoteClient, routes tool calls through the authenticated
sandbox protocol, and meters every model RPC before it can reach the provider.
"""
import json
import os
from pathlib import Path
import time

from runtime.common import Fault
from runtime.harness import Harness
from baf.artifacts import read_file

MAX_REQUEST_BYTES = 100_000
CALL_RESERVATION = 130_000


def normalized_usage(value, *, complete=None):
    if not isinstance(value, dict):
        return None
    valid = {k:v for k,v in value.items() if k in ('prompt_tokens','completion_tokens','total_tokens')
             and type(v) is int and 0 <= v <= 1_000_000_000}
    if not valid:
        return None
    total=valid.get('total_tokens')
    if total is None:
        return {'complete':False,'total_tokens':valid.get('prompt_tokens',0)+valid.get('completion_tokens',0)}
    known_sum=valid.get('prompt_tokens',0)+valid.get('completion_tokens',0)
    if total<known_sum:
        return {'complete':False,'total_tokens':known_sum}
    if all(k in valid for k in ('prompt_tokens','completion_tokens')):
        if total != valid['prompt_tokens']+valid['completion_tokens']:
            return {'complete':False,'total_tokens':max(total,valid['prompt_tokens']+valid['completion_tokens'])}
        return {'complete':complete is not False,'input_tokens':valid['prompt_tokens'],
                'output_tokens':valid['completion_tokens'],'total_tokens':total}
    return {'complete':complete is not False,'total_tokens':total}


def write_json(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(value,ensure_ascii=True,allow_nan=False).encode()+b'\n'
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb',closefd=False) as stream:
            stream.write(data);stream.flush();os.fsync(fd)
    finally:
        os.close(fd)


class MeteredModel:
    def __init__(self,campaign,handle,proxy):
        self.campaign,self.handle,self.proxy=campaign,handle,proxy
        self.calls=0

    def __call__(self,op,**args):
        if op!='complete' or set(args)!={'messages','tools'}:
            raise Fault('validation','Benchmark model accepts complete/messages/tools only')
        body={'v':0,'op':op,**args}
        if len(json.dumps(body,ensure_ascii=True,allow_nan=False).encode())>MAX_REQUEST_BYTES:
            raise Fault('budget','Model request exceeds frozen byte bound',413)
        # Budget includes request serialization/tokenizer framing headroom and
        # <=4096 output tokens. Unknown usage retains this reservation.
        ticket=self.campaign.begin_call(self.handle,CALL_RESERVATION)
        self.calls+=1
        directory=self.campaign.root/'transcripts'/self.handle
        try:
            write_json(directory/f'{self.calls:03}-request.json',body)
            result=self.proxy(op,**args)
        except BaseException as exc:
            details=getattr(exc,'details',None)
            details=details if isinstance(details,dict) else {}
            usage=({'complete':True,'total_tokens':0} if details.get('request_maybe_sent') is False else
                   normalized_usage(details.get('usage'),complete=details.get('usage_complete',False)))
            self.campaign.finish_call(ticket,usage)
            raise
        else:
            if not isinstance(result,dict):
                self.campaign.finish_call(ticket,None)
                raise Fault('model','Model returned malformed benchmark response',502)
            self.campaign.finish_call(ticket,normalized_usage(result.get('usage'),complete=result.get('usage_complete')))
            write_json(directory/f'{self.calls:03}-response.json',result)
            return result


class BorrowedSandbox:
    """One virtual Harness session mapped to one RemoteClient-owned manager SID."""
    def __init__(self,remote_client,manager):
        self.client,self.manager=remote_client,manager
        self.manager_sid=remote_client.session_id
        self.workspace=remote_client.workspace
        if not isinstance(self.manager_sid,str) or not self.manager_sid:
            raise Fault('auth','Borrowed manager session is not connected',403)
        self.virtual_sid=None
        self.released=False

    def __call__(self,op,**args):
        if not self.released and (self.client.session_id!=self.manager_sid or self.client.workspace!=self.workspace):
            raise Fault('auth','Borrowed client binding changed',403)
        if op=='provision':
            if (self.virtual_sid is not None or args.get('workspace')!=self.workspace
                    or args.get('mode')!='rw' or self.released):
                raise Fault('auth','Borrowed workspace binding differs',403)
            self.virtual_sid=args['session_id']
            return {'v':0,'session_id':self.virtual_sid,'mode':'rw'}
        if args.get('session_id')!=self.virtual_sid or self.virtual_sid is None:
            raise Fault('auth','Borrowed session identity differs',403)
        if op=='release':
            if not self.released:
                self.client.release(self.manager_sid)
                self.released=True
            return {'v':0,'session_id':self.virtual_sid,'released':True}
        if self.released and op=='cancel':
            return {'v':0,'session_id':self.virtual_sid,'cancelled':True}
        if self.released or op not in ('exec','start','events','collect','cancel'):
            raise Fault('auth','Borrowed operation not allowed',403)
        return self.manager(op,**{**args,'session_id':self.manager_sid})

    def execute(self,*,on_event=None,**args):
        # Existing synchronous v0 endpoint; same isolated command backend.
        return self('exec',**args)


def agent_request(prompt):
    return ('Implement the Python function specified below in solution.py, preserving its signature. '
            'The file initially contains this same specification. You may use tools and write your own '
            'checks from the specification. Official evaluation data is unavailable. '
            'Finish after saving and checking the file.\n\n'+prompt)


def run_agent_task(task,workspace,client,manager,metered,artifact_dir,*,max_steps=16,run_timeout=600):
    workspace=Path(workspace)
    (workspace/'solution.py').write_text(task['prompt'])
    started=time.monotonic();harness=sandbox=None;sid=None;events=[];code=None
    result={'generation_success':False,'cleanup_ok':False,'outcome':'error','error_kind':None}
    try:
        client.create(str(workspace.resolve()),'rw')
        sandbox=BorrowedSandbox(client,manager)
        harness=Harness(sandbox,metered,Path(artifact_dir)/'metadata',max_steps=max_steps,
                        run_timeout=run_timeout,policy='plan-execute')
        sid=harness.create('humaneval-'+task['task_id'],client.workspace,'rw')['session_id']
        rid=harness.message(sid,'one-candidate',agent_request(task['prompt']))['run_id']
        state=harness.session(sid);worker=state['current']['thread']
        worker.join(run_timeout+160)
        if worker.is_alive():
            harness.cancel(sid)
            worker.join(150)
        if worker.is_alive():
            raise Fault('timeout','Agent worker did not finish; do not resume paid work',504)
        events=list(state['events'])
        final=next(e for e in reversed(events) if e.get('type')=='result' and e.get('run_id')==rid)
        result.update(generation_success=final['outcome']=='success',outcome=final['outcome'],
                      error_kind=(final.get('error') or {}).get('kind'),model_calls=final.get('model_calls'),
                      tool_calls=final.get('tool_calls'),tokens=final.get('tokens'))
    except Exception as exc:
        result['error_kind']=getattr(exc,'kind',type(exc).__name__)
    finally:
        try:
            if harness is not None and sid is not None:
                harness.release(sid)
            elif client.session_id is not None:
                client.release(client.session_id)
            result['cleanup_ok']=True
        except Exception:
            result.update(generation_success=False,error_kind='cleanup')
        finally:
            if harness is not None:
                harness.close()
            client.close()
        result['duration_ms']=round((time.monotonic()-started)*1000,3)
    # Snapshot only after command processes and the owning mount were released.
    try:
        code=read_file(workspace,'solution.py').decode('utf-8')
    except (OSError,ValueError,UnicodeError):
        result.update(generation_success=False,error_kind=result['error_kind'] or 'missing_candidate')
    write_json(Path(artifact_dir)/'events.json',events)
    return result,code
