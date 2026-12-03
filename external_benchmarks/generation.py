"""HumanEval+ generation transport and nonexecuting candidate extraction.

No provider request happens at import, construction or probe. Explicit complete
calls execute once inside the selected existing proxy image, keeping credentials
on that host. This module never retries ambiguous RPCs or executes candidate code.
"""
import ast
import hashlib
import json
import keyword
from pathlib import Path
import re
import shlex
import subprocess

from runtime.common import Fault

MAX_REQUEST_BYTES = 100000
MAX_RESPONSE_BYTES = 1048576
PROMPT_TEMPLATE_VERSION = "evalplus-v0.3.1-openai-chat"
SANITIZER_VERSION = "first-python-fence-ast-entrypoint-v1"
INSTRUCTION = "Please provide a self-contained Python script that solves the following problem in a markdown code block:"
PROMPT_SOURCES = (
    "https://github.com/evalplus/evalplus/blob/v0.3.1/evalplus/codegen.py#L172-L174",
    "https://github.com/evalplus/evalplus/blob/v0.3.1/evalplus/provider/openai.py#L21",
)


def build_messages(task_prompt):
    """Official EvalPlus0.3.1 OpenAI chat wrapper; only public task.prompt."""
    if not isinstance(task_prompt, str) or not task_prompt.strip():
        raise ValueError("Expected a nonempty public task prompt")
    return [{"role": "user", "content": INSTRUCTION + "\n```python\n" + task_prompt.strip() + "\n```"}]


def build_prompt(task_prompt):
    return build_messages(task_prompt)[0]["content"]


def template_metadata():
    template = INSTRUCTION + "\n```python\n{task_prompt.strip()}\n```"
    return {"version": PROMPT_TEMPLATE_VERSION, "source_urls": list(PROMPT_SOURCES),
            "template_sha256": hashlib.sha256(template.encode()).hexdigest(),
            "sanitizer_version": SANITIZER_VERSION,
            "sanitizer_is_official_evalplus": False}


def extract_candidate(text, entry_point):
    """First Python/untagged fence or full source, unchanged except final LF.

    AST parsing checks syntax and the named module-level function. It neither
    imports code nor removes initialization/tests, repairs errors or chooses a
    later candidate. This is declared extraction, not EvalPlus tree-sitter sanitize.
    """
    if (not isinstance(text, str) or len(text.encode()) > MAX_RESPONSE_BYTES
            or not isinstance(entry_point, str) or not entry_point.isidentifier()
            or keyword.iskeyword(entry_point)):
        raise ValueError("Invalid candidate or entry point")
    fence = re.search(r"^[ \t]*```(?:python3?|py)?[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*(?:\r?\n|$)",
                      text, flags=re.M | re.S | re.I)
    code = fence.group(1) if fence else text
    if not code.strip():
        raise ValueError("First candidate is empty")
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise ValueError("First candidate is not valid Python") from None
    if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == entry_point
               for node in tree.body):
        raise ValueError("First candidate does not define the entry point")
    return code if code.endswith("\n") else code + "\n"


# This code runs only within a selected existing container. No key, environment
# dump, provider URL or provider response headers leave that container.
INNER_BRIDGE = r"""
import hashlib,json,math,os,re,sys,urllib.error,urllib.request
sys.path.insert(0,'/app')
from runtime.common import Fault,Remote

MAX=1048576
ALLOWED={'llm-proxy':{'complete'},'sandbox-manager':{'provision','start','events','exec','release','cancel','collect'}}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def usage(value):
    if not isinstance(value,dict): return {}
    return {key:value[key] for key in ('prompt_tokens','completion_tokens','total_tokens')
            if type(value.get(key)) is int and 0<=value[key]<=1000000000}

def emit(value): print(json.dumps(value,ensure_ascii=False,allow_nan=False))

request_started=False
known_usage={}
known_complete=False
runtime={}
try:
    data=json.loads(sys.stdin.read(100001))
    service=data['service']; action=data['action']; body=data.get('body')
    if service not in ALLOWED or action not in ('probe','rpc'): raise ValueError()
    if action=='rpc' and (not isinstance(body,dict) or body.get('v')!=0 or body.get('op') not in ALLOWED[service]): raise ValueError()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open('http://127.0.0.1:8000/health',timeout=5) as response:
        health=json.loads(response.read(MAX+1))
    if health.get('service')!=service or health.get('status')!='ok': raise ValueError()
    runtime={'service':service,'health':'ok'}
    if service=='llm-proxy':
        extra=json.loads(os.environ.get('LLM_EXTRA_JSON') or '{}')
        if not isinstance(extra,dict): raise ValueError()
        base_max=extra.get('max_tokens',2048)
        base_temp=extra.get('temperature')
        if type(base_max) is not int or not 1<=base_max<=4096: raise ValueError()
        if base_temp is not None and (type(base_temp) not in (int,float) or not math.isfinite(base_temp)): raise ValueError()
        if (health.get('mode')!='live' or os.environ.get('LLM_MODE')!='live'
                or os.environ.get('LLM_MODEL')!=data['expected_model']
                or base_max!=data['expected_base_max_tokens']): raise ValueError()
        settings=data['generation_settings']
        if (not isinstance(settings,dict) or set(settings)!={'temperature','max_tokens'}
                or type(settings['max_tokens']) is not int or not 1<=settings['max_tokens']<=4096
                or type(settings['temperature']) not in (int,float)
                or not math.isfinite(settings['temperature']) or not 0<=settings['temperature']<=2): raise ValueError()
        def options_hash(value):
            return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        server_hash=options_hash(extra)
        applied_hash=options_hash({**extra,**settings})
        expected_hash=data.get('expected_extra_sha256')
        if expected_hash is not None and (not isinstance(expected_hash,str)
                or not re.fullmatch('[0-9a-f]{64}',expected_hash) or server_hash!=expected_hash): raise ValueError()
        runtime.update(mode='live',model=data['expected_model'],
                       base_parameters={'max_tokens':base_max,'temperature':base_temp},
                       applied_parameters=dict(settings),ephemeral_model_proxy=True,
                       server_extra_sha256=server_hash,applied_extra_sha256=applied_hash)
    if action=='probe':
        emit({'ok':True,'runtime':runtime,'request_maybe_sent':False})
    elif service=='llm-proxy':
        from runtime.llm_proxy import ModelProxy
        applied={**extra,**settings}
        model=ModelProxy(mode='live',url=os.environ.get('LLM_PROVIDER_URL',''),
                         key=os.environ.get('LLM_API_KEY',''),model=data['expected_model'],extra=applied,
                         proxy_url=os.environ.get('LLM_HTTP_PROXY',''),
                         proxy_socket=os.environ.get('LLM_PROXY_SOCKET',''),
                         timeout=float(os.environ.get('LLM_TIMEOUT','90')))
        request_started=True
        result=model.dispatch(body)
        result['usage']=usage(result.get('usage'))
        result['usage_complete']='total_tokens' in result['usage'] and result.get('usage_complete') is not False
        known_usage=result['usage']; known_complete=result['usage_complete']
        if result.get('provider')!='live' or result.get('model')!=data['expected_model']: raise ValueError()
        emit({'ok':True,'result':result,'runtime':runtime,'request_maybe_sent':True})
    else:
        request_started=True
        result=Remote('http://127.0.0.1:8000',os.environ['INTERNAL_TOKEN'],timeout=data['rpc_timeout'])(
            body['op'],**{k:v for k,v in body.items() if k not in ('v','op')})
        emit({'ok':True,'result':result,'runtime':runtime,'request_maybe_sent':True})
except Fault as exc:
    details=exc.details if isinstance(exc.details,dict) else {}
    known=usage(details.get('usage'))
    clean={'usage':known,'usage_complete':'total_tokens' in known and details.get('usage_complete') is not False,
           'request_maybe_sent':request_started}
    for key in ('category','http_status','finish_reason'):
        item=details.get(key)
        if (key=='http_status' and type(item) is int and 100<=item<=599
                or key=='category' and item in ('http','timeout','transport','invalid_response','finish_reason')
                or key=='finish_reason' and item in ('length','content_filter','function_call','stop','tool_calls','other')):
            clean[key]=item
    kind=exc.kind if exc.kind in ('model','validation','busy','timeout','cancelled','cleanup','transport','sandbox') else 'transport'
    emit({'ok':False,'runtime':runtime,'request_maybe_sent':request_started,
          'error':{'kind':kind,'status':exc.status,'message':'Selected service request failed',
                   'retryable':False,'details':clean}})
except Exception:
    emit({'ok':False,'runtime':runtime,'request_maybe_sent':request_started,
          'error':{'kind':'transport','status':503,'message':'Container bridge preflight or transport failed',
                   'retryable':False,'details':{'usage':known_usage,'usage_complete':known_complete,'request_maybe_sent':request_started}}})
"""


HOST_BRIDGE = r"""
import json,re,subprocess,sys
INNER=__INNER__
started=False
runtime={}
try:
    data=json.loads(sys.stdin.read(100001))
    service=data['service']; project=data['project']
    if service not in ('llm-proxy','sandbox-manager') or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}',project): raise ValueError()
    listing=subprocess.run(['docker','ps','--no-trunc','--filter','label=com.docker.compose.project='+project,
                            '--filter','label=com.docker.compose.service='+service,'--format','{{.ID}}'],
                           capture_output=True,text=True,timeout=10,check=True).stdout.split()
    if len(listing)!=1 or not re.fullmatch('[0-9a-f]{64}',listing[0]): raise ValueError()
    cid=listing[0]
    template='{"id":{{json .Id}},"image":{{json .Image}},"running":{{json .State.Running}},"project":{{json (index .Config.Labels "com.docker.compose.project")}},"service":{{json (index .Config.Labels "com.docker.compose.service")}}}'
    observed=json.loads(subprocess.run(['docker','inspect','--format',template,cid],
                                      capture_output=True,text=True,timeout=10,check=True).stdout)
    if (observed.get('id')!=cid or observed.get('running') is not True
            or observed.get('project')!=project or observed.get('service')!=service
            or not re.fullmatch('sha256:[0-9a-f]{64}',observed.get('image',''))
            or data.get('expected_image') is not None and observed['image']!=data['expected_image']): raise ValueError()
    runtime={'container_id':cid,'image_id':observed['image'],'compose_project':project,'service':service}
    started=data['action']=='rpc'
    output=subprocess.run(['docker','exec','-i',cid,'python3','-B','-I','-c',INNER],
                          input=json.dumps(data,ensure_ascii=False,allow_nan=False),capture_output=True,text=True,
                          timeout=data['rpc_timeout']+15,check=True).stdout
    if len(output.encode())>1048576: raise ValueError()
    result=json.loads(output)
    if not isinstance(result,dict): raise ValueError()
    result['runtime']={**runtime,**result.get('runtime',{})}
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
except Exception:
    print(json.dumps({'ok':False,'runtime':runtime,'request_maybe_sent':started,
          'error':{'kind':'transport','status':503,'message':'SSH Docker bridge discovery or transport failed',
                   'retryable':False,'details':{'usage':{},'usage_complete':False,'request_maybe_sent':started}}}))
""".replace("__INNER__", repr(INNER_BRIDGE))


class SSHServiceProxy:
    """One SSH/Docker RPC at a time; only two allowlisted existing services."""
    OPERATIONS = {"llm-proxy": {"complete"}, "sandbox-manager":
                  {"provision", "start", "events", "exec", "release", "cancel", "collect"}}

    def __init__(self, service, ssh_host, ssh_config, project="project-a-cp1", *,
                 expected_image=None, timeout=150):
        if service not in self.OPERATIONS:
            raise ValueError("Service is not allowlisted")
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", ssh_host):
            raise ValueError("Use a validated SSH alias or user@host")
        config = str(ssh_config)
        if not config.startswith("/") or any(c in config for c in "\n\r\x00"):
            raise ValueError("Use an absolute SSH config path")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", project):
            raise ValueError("Invalid Compose project")
        if expected_image is not None and not re.fullmatch(r"sha256:[0-9a-f]{64}", expected_image):
            raise ValueError("Expected immutable image ID")
        if type(timeout) not in (int, float) or not 45 <= timeout <= 300:
            raise ValueError("Bound SSH timeout to45..300 seconds")
        self.service, self.ssh_host, self.ssh_config, self.project = service, ssh_host, config, project
        self.expected_image, self.timeout, self.last_probe = expected_image, timeout, None

    def _request(self, action, body=None):
        request = {"service": self.service, "project": self.project, "action": action,
                   "expected_image": self.expected_image,
                   "rpc_timeout": min(120, self.timeout - 35)}
        if body is not None:
            request["body"] = body
        return request

    def _invoke(self, request):
        try:
            encoded = json.dumps(request, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            raise Fault("validation", "Bridge input is not bounded JSON", details={"request_maybe_sent": False}) from None
        if len(encoded.encode()) > MAX_REQUEST_BYTES:
            raise Fault("validation", "Bridge input exceeds100000 bytes", details={"request_maybe_sent": False})
        argv = ["ssh", "-F", self.ssh_config, "-T", "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10",
                "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3",
                "-o", "ControlMaster=no", "-o", "ControlPath=none", self.ssh_host,
                shlex.join(["python3", "-I", "-c", HOST_BRIDGE])]
        maybe = request["action"] == "rpc"
        try:
            result = subprocess.run(argv, input=encoded, capture_output=True, text=True,
                                    timeout=self.timeout, check=False)
            if result.returncode or len(result.stdout.encode()) > MAX_RESPONSE_BYTES:
                raise ValueError()
            value = json.loads(result.stdout)
            if (not isinstance(value, dict) or type(value.get("ok")) is not bool
                    or not isinstance(value.get("runtime"), dict)
                    or value["ok"] and request["action"] == "rpc" and not isinstance(value.get("result"), dict)
                    or not value["ok"] and not isinstance(value.get("error"), dict)):
                raise ValueError()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise Fault("transport", "SSH bridge failed; request is never automatically retried", 503,
                        details={"usage": {}, "usage_complete": False, "request_maybe_sent": maybe}) from None
        self.last_probe = value.get("runtime")
        if not value["ok"]:
            error = value.get("error", {})
            details = error.get("details") if isinstance(error.get("details"), dict) else {}
            raise Fault(error.get("kind", "transport"), "Selected service request failed", error.get("status", 503),
                        False, details)
        return value

    def probe(self):
        return self._invoke(self._request("probe"))["runtime"]

    def __call__(self, op, **args):
        if op not in self.OPERATIONS[self.service] or "v" in args:
            raise Fault("validation", "RPC operation is not allowlisted", details={"request_maybe_sent": False})
        return self._invoke(self._request("rpc", {"v": 0, "op": op, **args}))["result"]


class SSHModelProxy(SSHServiceProxy):
    def __init__(self, ssh_host, ssh_config, project="project-a-cp1", *, expected_model,
                 expected_max_tokens=4096, expected_base_max_tokens=2048, generation_settings=None,
                 expected_image=None, expected_extra_sha256=None, timeout=150):
        super().__init__("llm-proxy", ssh_host, ssh_config, project,
                         expected_image=expected_image, timeout=timeout)
        if (not isinstance(expected_model, str) or not expected_model or len(expected_model) > 200
                or any(ord(c) < 33 or ord(c) > 126 for c in expected_model)):
            raise ValueError("Expected exact public model ID")
        if (type(expected_max_tokens) is not int or not 1 <= expected_max_tokens <= 4096
                or type(expected_base_max_tokens) is not int or not 1 <= expected_base_max_tokens <= 4096):
            raise ValueError("Invalid explicit model output bound")
        settings = {"temperature": 0, "max_tokens": expected_max_tokens}
        if generation_settings is not None:
            if not isinstance(generation_settings, dict) or set(generation_settings) - set(settings):
                raise ValueError("Generation overrides are limited to temperature/max_tokens")
            settings.update(generation_settings)
        if (type(settings["max_tokens"]) is not int or settings["max_tokens"] != expected_max_tokens
                or type(settings["temperature"]) not in (int, float) or not 0 <= settings["temperature"] <= 2):
            raise ValueError("Invalid benchmark generation settings")
        if expected_extra_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", expected_extra_sha256):
            raise ValueError("Invalid expected server options fingerprint")
        self.expected_model, self.expected_base_max_tokens = expected_model, expected_base_max_tokens
        self.expected_extra_sha256 = expected_extra_sha256
        self.generation_settings = settings

    def _request(self, action, body=None):
        request = super()._request(action, body)
        request.update(expected_model=self.expected_model,
                       expected_base_max_tokens=self.expected_base_max_tokens,
                       generation_settings=self.generation_settings,
                       expected_extra_sha256=self.expected_extra_sha256)
        return request

    def __call__(self, op="complete", **args):
        if op != "complete" or set(args) != {"messages", "tools"}:
            raise Fault("validation", "Expected complete with messages/tools", details={"request_maybe_sent": False})
        if (not isinstance(args["messages"], list) or not all(isinstance(m, dict) for m in args["messages"])
                or not isinstance(args["tools"], list)):
            raise Fault("validation", "Expected structured messages/tools", details={"request_maybe_sent": False})
        result = super().__call__(op, **args)
        if (not isinstance(result, dict) or result.get("provider") != "live"
                or result.get("model") != self.expected_model or not isinstance(result.get("message"), dict)):
            reported = result.get("usage") if isinstance(result, dict) else None
            known = ({key: reported[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                      if type(reported.get(key)) is int and 0 <= reported[key] <= 1_000_000_000}
                     if isinstance(reported, dict) else {})
            raise Fault("model", "Bridge returned invalid model identity or message", 502,
                        details={"usage": known, "usage_complete": "total_tokens" in known
                                 and result.get("usage_complete") is not False, "request_maybe_sent": True})
        return result

    def complete_messages(self, messages, tools=None):
        return self("complete", messages=messages, tools=[] if tools is None else tools)

    def complete(self, task_prompt):
        result = self.complete_messages(build_messages(task_prompt), [])
        message = result["message"]
        if message.get("tool_calls"):
            raise Fault("model", "One-shot generation returned tools", 502,
                        details={"usage": result.get("usage", {}),
                                 "usage_complete": result.get("usage_complete", False), "request_maybe_sent": True})
        return {"content": message.get("content"), "provider": result["provider"], "model": result["model"],
                "usage": result.get("usage", {}), "usage_complete": result.get("usage_complete", False)}
