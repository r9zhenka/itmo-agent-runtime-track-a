import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
from unittest.mock import patch

import client.desktop as desktop
import client.remote as remote_module
from runtime.common import Fault

ROOT = Path('/home/r9zhenka/Desktop/ai talent hub/agentic_course/itmo-agent-runtime-track-a')
tracked = ['client/desktop.py', 'client/presentation.py']
before = {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in tracked}
checks = []
callback_errors = []
clients = []
views = []
windows = []
original_tk = tk.Tk
original_view = desktop.ChatView
original_history = desktop.HistoryWindow
mode = 'local'


def pump(root, condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, 'UI condition timed out'
        root.update()
        time.sleep(.01)
    root.update()


def disabled(widget):
    return str(widget.cget('state')) == 'disabled'


def convo(sid):
    return {'session_id':sid, 'workspace':'demo', 'mode':'rw', 'status':'closed'}


class FakeClient:
    def __init__(self, server, token):
        self.server, self.token = server, token
        self.creates, self.sends, self.watches = [], [], []
        self.allow_final, self.cancelled, self.released = threading.Event(), threading.Event(), threading.Event()
        self.blocked_watch, self.old_history = threading.Event(), threading.Event()
        self.old_started = threading.Event()
        self.subscriptions = {}
        if mode == 'remote':
            self.allow_final.set()
        clients.append(self)
    def create(self, folder, access):
        self.creates.append((folder, access))
        return 'fixed-session'
    def send(self, sid, text):
        self.sends.append((sid,text,self.token))
        return 'run-'+str(len(self.sends))
    def watch(self, sid, run, after=0):
        self.watches.append((sid,run,after))
        index = int(run.split('-')[1])
        self.subscriptions[run] = self.subscriptions.get(run,0)+1
        def event(seq, kind, **kw):
            return {'v':0,'seq':seq,'session_id':sid,'run_id':run,'trace_id':run,'type':kind,**kw}
        if index == 1:
            yield event(1,'started')
            yield event(2,'model',model='fixed-model',provider='fake-only')
            yield event(3,'tool_start',tool='ReadFile')
            yield event(4,'tool_progress',tool='ReadFile',stage='running')
            yield event(5,'tool_result',tool='ReadFile',result={'stdout':'fixed observation'})
            self.blocked_watch.set()
            assert self.allow_final.wait(5)
            yield event(6,'result',outcome='success',text="Ответ: 8137\n```python\nprint('fixed')\n```",tokens=12,tool_calls=1,duration_ms=1000)
        elif index == 2:
            if self.subscriptions[run] == 1:
                yield event(7,'started')
                yield event(8,'tool_start',tool='ReadFile')
                raise Fault('transport','Fixed test stream interruption',502,True)
            assert after == 8, after
            yield event(9,'model',model='fixed-model',provider='fake-only')
            yield event(10,'result',outcome='error',text='Partial fixed answer',error={'kind':'history','message':'Fixed history persistence error'},history_persisted=False)
        else:
            yield event(11,'started')
            self.blocked_watch.set()
            assert self.cancelled.wait(5)
            yield event(12,'result',outcome='cancelled',tokens=0,tool_calls=0)
    def cancel(self,sid):
        self.cancelled.set()
        return {'v':0,'cancelled':True}
    def release(self,sid):
        self.released.set()
        return {'v':0,'released':True}
    def close(self):
        self.released.set()
    def history_list(self,before=None):
        return {'conversations':[convo('one')] if before is None else [convo('two')],
                'next_before':1 if before is None else None}
    def history_get(self,sid,after=0):
        if sid == 'one':
            self.old_started.set()
            assert self.old_history.wait(5)
        return {'conversation':convo(sid),'messages':[{'seq':after+1,'role':'assistant','text':f'{sid}-{after}',
                   'status':'success','created_at':1,'run_id':'fixed'}], 'next_after':1 if after == 0 else None}


class FakeProcess:
    def __init__(self):
        self.code = None
    def poll(self):
        return self.code


class FakeRemote(FakeClient):
    def __init__(self,token,**kwargs):
        super().__init__('fixed-remote',token)
        self.process = FakeProcess()
    def ensure_connected(self):
        if self.process is None or self.process.poll() is not None:
            raise Fault('transport','Fixed disconnected tunnel',503)


def capture_view(root,values,remote):
    view = original_view(root,values,remote)
    views.append((view,values))
    return view


def capture_history(root,client):
    window = original_history(root,client)
    window.window.withdraw()
    windows.append(window)
    return window


def cancel_timers(root):
    for timer in root.tk.call('after','info'):
        root.after_cancel(timer)


def local_scenario(root):
    view, values = views[-1]
    pump(root,lambda: bool(view.prompt.bind('<Control-Return>')))
    assert disabled(view.send) and not disabled(view.connect)
    view.choose.invoke()
    assert values['folder'].get() == 'demo'
    checks.append('browse callback + CtrlEnter binding + initial controls')
    view.history.invoke()
    history=windows[-1]
    pump(root,lambda:len(history.conversations)==1)
    client=history.client
    assert client.creates == []
    history.more_list.invoke()
    pump(root,lambda:len(history.conversations)==2)
    history.listbox.selection_set(0)
    history.select()
    pump(root,client.old_started.is_set)
    history.listbox.selection_clear(0,'end')
    history.listbox.selection_set(1)
    history.select()
    pump(root,lambda:'two-0' in history.transcript.get('1.0','end'))
    client.old_history.set()
    history.more_messages.invoke()
    pump(root,lambda:'two-1' in history.transcript.get('1.0','end'))
    assert 'one-' not in history.transcript.get('1.0','end')
    assert disabled(history.transcript) and disabled(history.more_messages) and disabled(history.more_list)
    history.refresh()
    pump(root,lambda:len(history.conversations)==1)
    history.close()
    checks.append('local history before Connect + both paginations + stale RPC rejected + refresh + readonly')
    view.connect.invoke()
    active=clients[-1]
    pump(root,lambda:view.connection.get()=='Connected')
    assert active.creates == [('demo','rw')]
    values['token'].set('changed-after-connect')
    view.prompt.insert('1.0','Фиксированный запрос')
    view.send.invoke()
    pump(root,lambda:active.blocked_watch.is_set() and view.connection.get()=='Working…')
    assert active.sends == [('fixed-session','Фиксированный запрос','fixed-token')]
    assert disabled(view.send) and disabled(view.connect) and not disabled(view.cancel)
    active.allow_final.set()
    pump(root,lambda:view.connection.get()=='Connected' and 'Ответ: 8137' in view.output.get('1.0','end'))
    assert "print('fixed')" in view.output.get('1.0','end')
    assert 'tool_progress' in view.events.get('1.0','end')
    assert 'fixed-model' in view.model.get()
    for text in (view.output,view.events):
        assert disabled(text)
        contents=text.get('1.0','end')
        text.insert('end','must-not-insert')
        assert text.get('1.0','end') == contents
    checks.append('connect/send fixed token captured + live events/model + fenced code + readonly chat/events')
    view.prompt.insert('1.0','Second fixed request')
    view.send.invoke()
    pump(root,lambda:not disabled(view.reconnect))
    view.reconnect.invoke()
    pump(root,lambda:'Fixed history persistence error' in view.output.get('1.0','end'))
    assert active.watches[-1] == ('fixed-session','run-2',8)
    assert 'Partial fixed answer' in view.output.get('1.0','end')
    assert view.output.get('1.0','end').count('Second fixed request') == 1
    checks.append('watch interruption + reconnect cursor8 + no duplicate user + partial/error rendering')
    pump(root,lambda:not disabled(view.send))
    active.blocked_watch.clear()
    view.prompt.insert('1.0','Third fixed request')
    view.send.invoke()
    pump(root,active.blocked_watch.is_set)
    view.cancel.invoke()
    pump(root,lambda:'Run cancelled.' in view.output.get('1.0','end'))
    assert active.cancelled.is_set()
    checks.append('cancel callback + cancelled final rendering')
    cancel_timers(root)
    root.tk.call(root.protocol('WM_DELETE_WINDOW'))
    assert active.released.wait(3)
    checks.append('window close releases active session')


def remote_scenario(root):
    view,values=views[-1]
    count=len(windows)
    view.history.invoke()
    pump(root,lambda:'Click Connect before viewing history' in view.output.get('1.0','end'))
    assert len(windows)==count
    view.choose.invoke()
    assert Path(values['folder'].get()).is_absolute()
    view.connect.invoke()
    active=clients[-1]
    pump(root,lambda:view.connection.get()=='Connected')
    assert isinstance(active,FakeRemote)
    view.history.invoke()
    history=windows[-1]
    pump(root,lambda:len(history.conversations)==1)
    history.close()
    active.process.code=1
    pump(root,lambda:view.connection.get()=='Disconnected')
    assert disabled(view.send) and disabled(view.reconnect) and not disabled(view.connect)
    count=len(windows)
    view.history.invoke()
    pump(root,lambda:'before viewing history.' in view.output.get('1.0','end'))
    assert len(windows)==count
    checks.append('remote preconnect History guard + absolute folder + connected History + disconnect controls')
    cancel_timers(root)
    root.tk.call(root.protocol('WM_DELETE_WINDOW'))
    assert active.released.wait(3)


def capture_tk():
    root=original_tk()
    root.withdraw()
    root.report_callback_exception=lambda *args:callback_errors.append(repr(args))
    root.mainloop=lambda: (local_scenario(root) if mode=='local' else remote_scenario(root))
    return root


with tempfile.TemporaryDirectory(prefix='cp3-ui-fake-') as tmp:
    folder=Path(tmp)/'demo'
    folder.mkdir()
    try:
        with patch.object(desktop.tk,'Tk',capture_tk), patch.object(desktop,'ChatView',capture_view), \
             patch.object(desktop,'HistoryWindow',capture_history), patch.object(desktop,'Client',FakeClient), \
             patch.object(remote_module,'RemoteClient',FakeRemote), \
             patch.object(desktop.filedialog,'askdirectory',return_value=str(folder)):
            desktop.launch('http://fixed.invalid','fixed-token',tmp)
            mode='remote'
            desktop.launch('http://fixed.invalid','fixed-token',tmp,
                           remote={'ssh_host':'fake-host','server_repo':'/fake/repo'})
    finally:
        for c in clients:
            c.allow_final.set()
            c.cancelled.set()
            c.old_history.set()
        for view,_ in views:
            try:
                root=view.prompt.winfo_toplevel()
                if root.winfo_exists():
                    cancel_timers(root)
                    root.destroy()
            except tk.TclError:
                pass
assert not callback_errors, callback_errors
assert before == {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in tracked}
print(json.dumps({'passed':True,'checks':checks,'callback_errors':callback_errors,
                  'source_unchanged':before,'backend':'actual Tk on DISPLAY with fake Client only'},ensure_ascii=False,indent=2))
