import json
import os

from baf.cases import cases, prompt
from .common import Fault, serve
from .model_recording import RecordingStore
from .provider_transport import provider_fault, request_json, safe_usage


class ModelProxy:
    def __init__(self, mode="replay", url="", key="", model="", extra=None,
                 proxy_url="", proxy_socket="", timeout=90, recording_dir=""):
        if mode not in ("replay", "live", "live-record", "recorded", "recorded-replay"):
            raise ValueError("Invalid LLM_MODE")
        if mode in ("live", "live-record") and (not url.startswith("https://") or not key or not model):
            raise ValueError("Live mode requires an HTTPS LLM_URL, LLM_API_KEY and LLM_MODEL")
        self.mode, self.url, self.key, self.model = mode, url, key, model
        self.recordings = (RecordingStore(recording_dir, writing=mode == "live-record")
                           if mode in ("live-record", "recorded", "recorded-replay") else None)
        if proxy_url and not proxy_url.startswith(("http://", "https://")):
            raise ValueError("LLM_HTTP_PROXY must be an HTTP(S) proxy URL")
        if proxy_url and proxy_socket:
            raise ValueError("Configure only one LLM proxy transport")
        if not 1 <= timeout <= 120:
            raise ValueError("LLM_TIMEOUT must be between 1 and 120 seconds")
        self.proxy_url, self.proxy_socket, self.timeout = proxy_url, proxy_socket, timeout
        self.extra = extra or {}
        if not isinstance(self.extra, dict):
            raise ValueError("LLM_EXTRA_JSON must be an object")
        if any(key in self.extra and (type(self.extra[key]) is not int or self.extra[key] != 1)
               for key in ("n", "best_of")):
            raise ValueError("Only one completion per provider request is allowed")
        if type(self.extra.get("max_tokens", 2048)) is not int or not 1 <= self.extra.get("max_tokens", 2048) <= 4096:
            raise ValueError("max_tokens must be an integer between 1 and 4096")
        if "max_completion_tokens" in self.extra:
            raise ValueError("Use max_tokens to keep the provider output budget explicit")
        if set(self.extra) & {"model", "messages", "tools", "stream"}:
            raise ValueError("LLM_EXTRA_JSON cannot override model, messages, tools or stream")

    def health(self):
        return {"status": "ok", "service": "llm-proxy", "v": 0, "mode": self.mode}

    def dispatch(self, body):
        if body.get("op") != "complete" or not isinstance(body.get("messages"), list) or not isinstance(body.get("tools"), list):
            raise Fault("validation", "Expected complete with messages and tools")
        if not all(isinstance(message, dict) for message in body["messages"]):
            raise Fault("validation", "Expected structured conversation messages")
        if self.mode == "replay":
            if any(tool.get("function", {}).get("name") == "write_plan"
                   for tool in body["tools"] if isinstance(tool, dict)):
                return self.replay_structured(body["messages"])
            return self.replay(body["messages"])
        if self.mode in ("recorded", "recorded-replay"):
            response, model = self.recordings.playback(body)
            result = self.validated(response)
            result.update(provider="recorded-replay", model=model,
                          recorded_usage=result["usage"], usage={"total_tokens": 0})
            return result
        ticket = self.recordings.begin(body, self.model) if self.recordings else None
        try:
            payload = {**self.extra, "model": self.model, "messages": body["messages"], "stream": False}
            payload.setdefault("max_tokens", 2048)
            if body["tools"]:
                payload["tools"] = body["tools"]
            response = request_json(self.url.rstrip("/") + "/chat/completions",
                payload, self.key, timeout=self.timeout,
                proxy_url=self.proxy_url, proxy_socket=self.proxy_socket)
            result = self.validated(response)
        except Fault as exc:
            # A mocked/legacy transport Fault must not expose its original text.
            details = getattr(exc, "details", None) or {}
            category = details.get("category")
            if category in ("http", "timeout", "transport", "invalid_response", "finish_reason"):
                status = details.get("http_status")
                if category == "http" and (type(status) is not int or not 100 <= status <= 599):
                    status = 502
                failure = provider_fault(category, http_status=status if category == "http" else None,
                                         finish_reason=details.get("finish_reason"), usage=details.get("usage"))
            else:
                failure = provider_fault("transport")
            if ticket:
                self.recordings.finish(ticket, failure=failure.as_dict()["error"], secret=self.key)
            raise failure from None
        if ticket:
            try:
                self.recordings.finish(ticket, response=response, secret=self.key)
            except (Fault, OSError, ValueError):
                raise provider_fault("invalid_response", usage=result["usage"]) from None
        return result

    def validated(self, response):
        usage = safe_usage(response.get("usage")) if isinstance(response, dict) else {}
        try:
            source = response["choices"][0]
            if source.get("finish_reason") not in ("stop", "tool_calls"):
                raise provider_fault("finish_reason", finish_reason=source.get("finish_reason") or "other", usage=usage)
            message = source["message"]
            if message.get("role") != "assistant":
                raise ValueError("role")
            if message.get("content") is not None and (not isinstance(message["content"], str) or len(message["content"]) > 65536):
                raise ValueError("content")
            calls = message.get("tool_calls", [])
            if not isinstance(calls, list) or len(calls) > 8:
                raise ValueError("calls")
            if bool(calls) != (source["finish_reason"] == "tool_calls"):
                raise ValueError("inconsistent finish reason")
            for call in calls:
                if (not isinstance(call["id"], str) or not isinstance(call["function"]["name"], str)
                        or not isinstance(call["function"]["arguments"], str)):
                    raise ValueError("call")
            return {"v": 0, "message": message, "usage": usage,
                    "provider": "live", "model": self.model}
        except (KeyError, ValueError, TypeError, IndexError, AttributeError):
            raise provider_fault("invalid_response", usage=usage) from None

    def replay_structured(self, messages):
        """Synthetic v2 fixture: inspect, plan, fixed public script, resolve plan.

        Match assistant calls to their own tool replies. Discovery and planning
        replies must not shift the index within the pre-existing task fixture.
        This exercises control flow only and is never a model-quality result.
        """
        from .harness_policy import STRUCTURED_START

        # This exact application note is emitted by RunPolicy.accept_response;
        # never treat an arbitrary user message with the same prefix as control.
        premature = (
            "Application control note: a final answer is premature. Inspect the workspace, "
            "create/update the current plan through write_plan, execute and check the work "
            "with workspace tools, then resolve all steps. At least one step must be completed. "
            "Progress annotations do not prove correctness. All calls share the original run budget."
        )
        starts = [i for i, message in enumerate(messages)
                  if message.get("role") == "user" and message.get("content") == STRUCTURED_START]
        if starts:
            boundary = starts[-1]
            users = [i for i in range(boundary) if messages[i].get("role") == "user"]
            latest = users[-1] if users else None
            later = [i for i in range(boundary + 1, len(messages))
                     if messages[i].get("role") == "user" and messages[i].get("content") != premature]
            if later:
                latest = later[-1]
        else:
            users = [i for i, message in enumerate(messages) if message.get("role") == "user"]
            latest = users[-1] if users else None
        if latest is None:
            raise Fault("validation", "No user message")
        task = next((case for case in cases() if prompt(case) == messages[latest].get("content")), None)
        if task is None:
            return self._structured_replay_response(content=(
                "Replay mode only supports the bundled BAF prompts. Configure LLM_MODE=live for arbitrary requests."))

        pending, replies = {}, {}
        for message in messages[latest + 1:]:
            if message.get("role") == "assistant":
                for call in message.get("tool_calls", []):
                    if isinstance(call, dict) and isinstance(call.get("id"), str):
                        pending[call["id"]] = call.get("function", {})
            elif message.get("role") == "tool":
                call_id = message.get("tool_call_id")
                if call_id in pending:
                    function = pending.pop(call_id)
                    try:
                        arguments = json.loads(function.get("arguments", ""))
                        result = json.loads(message.get("content", ""))
                    except (ValueError, TypeError):
                        continue
                    if isinstance(result, dict):
                        replies[call_id] = (function.get("name"), arguments, result)

        prefix = "replay-v2-" + task["id"]

        def completed(suffix, name, arguments):
            reply = replies.get(prefix + suffix)
            return reply[2] if reply and reply[:2] == (name, arguments) else None

        def call(suffix, name, arguments):
            return self._structured_replay_response(call_id=prefix + suffix, name=name, arguments=arguments)

        discovery = completed("-inspect", "ListFiles", {"path": "."})
        if discovery is None:
            return call("-inspect", "ListFiles", {"path": "."})
        if discovery.get("error"):
            raise Fault("validation", "Synthetic replay workspace inspection failed")

        items = [{"id": "work", "content": "Complete and check requested task", "status": "in_progress"}]
        initial = completed("-plan", "write_plan", {"revision": 0, "items": items})
        if initial is None:
            return call("-plan", "write_plan", {"revision": 0, "items": items})
        if initial.get("error") or initial.get("plan", {}).get("revision") != 1:
            raise Fault("validation", "Synthetic replay initial plan was not saved")

        for step, tool in enumerate(task["replay"]):
            suffix = f"-step-{step}"
            # Deliberate failing test commands are fixture observations too;
            # the independent checker decides whether the task is correct.
            if completed(suffix, tool["name"], tool["arguments"]) is None:
                return call(suffix, tool["name"], tool["arguments"])

        resolved = [{**items[0], "status": "completed"}]
        final_plan = completed("-resolve", "write_plan", {"revision": 1, "items": resolved})
        if final_plan is None:
            return call("-resolve", "write_plan", {"revision": 1, "items": resolved})
        if final_plan.get("error") or final_plan.get("plan", {}).get("revision") != 2:
            raise Fault("validation", "Synthetic replay final plan was not saved")
        return self._structured_replay_response(content=(
            "Synthetic replay finished; the independent checker determines whether the task passed."))

    @staticmethod
    def _structured_replay_response(*, content=None, call_id=None, name=None, arguments=None):
        message = {"role": "assistant", "content": content}
        if call_id is not None:
            message["tool_calls"] = [{"id": call_id, "type": "function", "function": {
                "name": name, "arguments": json.dumps(arguments)}}]
        return {"v": 0, "provider": "synthetic-replay", "model": "fixture-v1",
                "usage": {"total_tokens": 0}, "message": message}

    def replay(self, messages):
        users = [i for i, message in enumerate(messages) if message.get("role") == "user"]
        if not users:
            raise Fault("validation", "No user message")
        last = users[-1]
        task = next((case for case in cases() if prompt(case) == messages[last].get("content")), None)
        if task is None:
            return {"v": 0, "provider": "synthetic-replay", "model": "fixture-v1", "usage": {"total_tokens": 0},
                    "message": {"role": "assistant", "content": "Replay mode only supports the bundled BAF prompts. Configure LLM_MODE=live for arbitrary requests."}}
        step = sum(message.get("role") == "tool" for message in messages[last + 1:])
        if step >= len(task["replay"]):
            message = {"role": "assistant", "content": "Synthetic replay finished; the independent checker determines whether the task passed."}
        else:
            tool = task["replay"][step]
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"replay-{task['id']}-{step}", "type": "function",
                "function": {"name": tool["name"], "arguments": json.dumps(tool["arguments"])}}]}
        return {"v": 0, "provider": "synthetic-replay", "model": "fixture-v1", "usage": {"total_tokens": 0}, "message": message}


if __name__ == "__main__":
    serve(ModelProxy(os.getenv("LLM_MODE", "replay"), os.getenv("LLM_PROVIDER_URL", ""),
                     os.getenv("LLM_API_KEY", ""), os.getenv("LLM_MODEL", ""),
                     json.loads(os.getenv("LLM_EXTRA_JSON") or "{}"),
                     os.getenv("LLM_HTTP_PROXY", ""), os.getenv("LLM_PROXY_SOCKET", ""),
                     float(os.getenv("LLM_TIMEOUT", "90")), os.getenv("LLM_RECORDING_DIR", "")), os.environ["INTERNAL_TOKEN"])
