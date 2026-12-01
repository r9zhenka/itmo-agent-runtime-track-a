import argparse
import json
import os
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from collections import deque
from pathlib import Path

from baf.cases import cases, check, prepare, prompt
from baf.code_evaluator import FunctionEvaluator
from client.api import Client, settings
from client.remote import RemoteClient


def record_cleanup_failure(result, exc):
    result["cleanup_error"] = {"kind": getattr(exc, "kind", "transport"), "message": str(exc)}
    if not result.get("error_kind"):
        result["error_kind"] = "transport"
        result["reason"] = "Session cleanup failed: " + str(exc)
    result["pass"] = False


def run_case(client, case, root, repeat=1, code_evaluator=None, capture_events=False):
    name = "baf-" + case["id"].replace(".", "-") + "-" + uuid.uuid4().hex[:10]
    workspace = Path(root) / name
    sid, run, final, events = None, None, None, []
    result = {"task": case["id"], "repeat": repeat, "pass": False,
              "reason": "Run did not complete", "error_kind": None, "workspace": str(workspace)}
    started = time.monotonic()
    try:
        prepare(case, workspace)
        sid = client.create(str(workspace.resolve()) if isinstance(client, RemoteClient) else name)
        result["session_id"] = sid
        run = client.send(sid, prompt(case))
        result.update({"run_id": run, "trace_id": run})
        # Keep already received evidence if the iterator later raises. Constructing
        # list(watch(...)) discards those events when the stream is interrupted.
        for event in client.watch(sid, run):
            events.append(event)
        final = next(e for e in reversed(events) if e["type"] == "result" and e["run_id"] == run)
        result["generation_ms"] = round((time.monotonic() - started) * 1000, 3)
        if case.get("check") == "python_function" or case.get("code_task"):
            # Stop all agent processes before taking a stable data-only snapshot.
            # Hidden inputs/results never enter the agent's conversation.
            client.release(sid)
            sid = None
            code_evaluator = code_evaluator or FunctionEvaluator()
        verdict = check(case, workspace, events, code_evaluator)
        verdict["pass"] &= final["outcome"] == "success"
        if final["outcome"] != "success":
            verdict["reason"] = json.dumps(final.get("error", final["outcome"]))
        result.update({**verdict, "error_kind": (final.get("error") or {}).get("kind")})
    except Exception as exc:
        result.update({"pass": False, "reason": str(exc), "error_kind": getattr(exc, "kind", "unknown")})
    finally:
        model_events = [e for e in events if e.get("type") == "model" and e.get("run_id") == run]
        policies = {e.get("harness_policy") for e in model_events}
        result["harness_policy"] = next(iter(policies)) if len(policies) == 1 else None
        result["model_calls"] = final.get("model_calls") if final else None
        result["tool_calls"] = final.get("tool_calls") if final else None
        result["model_responses_observed"] = len(model_events)
        result["model_phases"] = {phase: sum(e.get("phase") == phase for e in model_events)
                                  for phase in sorted({e["phase"] for e in model_events if e.get("phase")})}
        result.update({
            "tokens": final["tokens"] if final is not None else sum(e.get("tokens", 0) for e in model_events),
            "model": ({"provider": model_events[0]["provider"], "model": model_events[0]["model"]}
                      if model_events else None),
            "event_cursor": max((e.get("seq", 0) for e in events), default=0),
            "usage_partial": (final is None or final.get("outcome") == "cancelled"
                              or (final.get("error") or {}).get("kind") in
                              ("model", "timeout", "transport", "unknown")),
        })
        result.setdefault("generation_ms", round((time.monotonic() - started) * 1000, 3))
        if sid:
            try:
                client.release(sid)
            except Exception as exc:
                record_cleanup_failure(result, exc)
        result["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
        if capture_events:
            result["_events"] = events
    return result


def budget_charge(result, reserve):
    uncertain = (result.get("usage_partial") or not result.get("model")
                 or result.get("error_kind") in ("model", "timeout", "transport", "unknown"))
    return max(result.get("tokens", 0), reserve if uncertain else 0)


def main():
    config = settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", default=os.getenv("SERVER_URL", "http://127.0.0.1:" + os.getenv("GATEWAY_PORT", config.get("GATEWAY_PORT", "18080"))))
    parser.add_argument("--token", default=os.getenv("CLIENT_TOKEN", config.get("CLIENT_TOKEN", "")))
    parser.add_argument("--root", default=os.getenv("WORKSPACE_ROOT", config.get("WORKSPACE_ROOT", "workspaces")))
    parser.add_argument("--pair", default="custom+replay")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--task")
    parser.add_argument("--output", default="results/baf.jsonl")
    parser.add_argument("--manifest", help="Frozen public pair manifest; verify local source before live calls")
    parser.add_argument("--resume", action="store_true", help="Skip already recorded attempts; never retry failed attempts")
    parser.add_argument("--events-output", help="Append full events of these fixed public BAF fixtures to JSONL")
    parser.add_argument("--ssh-host", help="Run against an SSH server, exporting each fresh local fixture")
    parser.add_argument("--server-repo")
    parser.add_argument("--ssh-config")
    parser.add_argument("--ssh-port", type=int, default=22)
    parser.add_argument("--gateway-port", type=int, default=18080)
    parser.add_argument("--token-budget", type=int, default=100000000,
                        help="Stop campaign before another run when reported usage reaches this budget")
    parser.add_argument("--parallel", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--run-token-reserve", type=int, default=4000000,
                        help="Reserve conservative headroom per in-flight run before scheduling")
    args = parser.parse_args()
    selected = [c for c in cases() if (not args.smoke or c["id"].endswith(".1")) and (not args.task or c["id"] == args.task)]
    if not selected or args.repeats < 1 or args.token_budget < args.run_token_reserve or args.run_token_reserve < 1:
        parser.error("Select an existing task and a positive repeat count")
    if args.ssh_host and not args.server_repo:
        parser.error("--ssh-host requires --server-repo")
    manifest = None
    previous = []
    output = Path(args.output)
    if args.resume and not args.manifest:
        parser.error("--resume requires a frozen manifest")
    if args.manifest:
        from scripts.cp3_experiment import load_json, validate_manifest, verify_snapshot, validate_record_manifest
        try:
            manifest = validate_manifest(load_json(args.manifest))
            verify_snapshot(manifest, Path(__file__).resolve().parents[1])
            if (args.pair != manifest["pair_label"] or args.repeats != manifest["repeats"]
                    or [case["id"] for case in selected] != manifest["tasks"]
                    or args.parallel != manifest["environment"]["parallel"]
                    or manifest["environment"]["transport"] != ("ssh-fuse" if args.ssh_host else "local-bind")):
                parser.error("Runner pair/tasks/repeats/parallel/transport differ from frozen manifest")
            if output.exists() and output.stat().st_size:
                if not args.resume:
                    parser.error("Manifest output already contains attempts; use --resume or a new campaign")
                from scripts.summarize_benchmark import load_records, validate_records
                previous = load_records([str(output)])
                validate_records(previous, set(manifest["tasks"]), manifest["repeats"], [args.pair])
                seen = set()
                for row in previous:
                    validate_record_manifest(row, manifest)
                    key = (row["task"], row["repeat"])
                    if key in seen:
                        parser.error("Duplicate recorded attempt; refusing resume")
                    seen.add(key)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.error(str(exc))
    if args.events_output:
        if Path(args.events_output).resolve() == output.resolve():
            parser.error("Events and result paths must differ")
        try:
            Path(args.events_output).parent.mkdir(parents=True, exist_ok=True)
            with Path(args.events_output).open("a", encoding="utf-8"):
                pass  # Fail before any model request if archive cannot be opened.
        except OSError:
            parser.error("Cannot open events archive for append")
    def execute(case, repeat):
        client = (RemoteClient(args.token, args.ssh_host, args.server_repo, args.ssh_port,
                               args.gateway_port, args.ssh_config) if args.ssh_host else Client(args.server, args.token))
        try:
            result = run_case(client, case, args.root, repeat, **({"capture_events": True} if args.events_output else {}))
        except Exception as exc:
            result = {"task": case["id"], "repeat": repeat, "pass": False, "reason": str(exc),
                      "error_kind": getattr(exc, "kind", "unknown")}
        finally:
            if isinstance(client, RemoteClient):
                try:
                    client.close()
                except Exception as exc:
                    record_cleanup_failure(result, exc)
        return result
    output.parent.mkdir(parents=True, exist_ok=True)
    passed = sum(bool(row["pass"]) for row in previous)
    total = len(previous)
    tokens = sum(row.get("tokens", 0) for row in previous)
    charged = sum(budget_charge(row, args.run_token_reserve) for row in previous)
    checkpoints = [row.get("campaign_budget_charged", 0) for row in previous]
    if any(type(value) is not int or value < 0 for value in checkpoints):
        parser.error("Invalid prior campaign budget checkpoint")
    charged = max([charged, *checkpoints])
    done = {(row["task"], row["repeat"]) for row in previous}
    jobs = deque((case, repeat) for case in selected for repeat in range(1, args.repeats + 1)
                 if (case["id"], repeat) not in done)
    invalid_metadata = False

    def campaign_exit(code):
        if manifest:
            try:
                verify_snapshot(manifest, Path(__file__).resolve().parents[1])
            except ValueError as exc:
                print("Campaign source audit failed: " + str(exc), flush=True)
                return 3
        return code

    with output.open("a", encoding="utf-8") as file, ThreadPoolExecutor(max_workers=args.parallel) as pool:
        pending = set()
        while pending or jobs:
            while jobs and not invalid_metadata and len(pending) < args.parallel:
                if charged + (len(pending) + 1) * args.run_token_reserve > args.token_budget:
                    break
                job = jobs.popleft()
                pending.add(pool.submit(execute, *job))
            if not pending:
                if invalid_metadata:
                    return campaign_exit(3)
                if jobs:
                    print("Campaign budget headroom exhausted; remaining runs were not started.")
                    return campaign_exit(2)
                break
            completed, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                result = future.result()
                result["pair_label"] = args.pair
                result["timestamp"] = time.time()
                tokens += result.get("tokens", 0)
                # Failed requests can consume provider tokens without reporting usage.
                charged += budget_charge(result, args.run_token_reserve)
                result["campaign_tokens"] = tokens
                result["campaign_budget_charged"] = charged
                result["quality_evaluation"] = result.get("model", {}).get("provider") == "live" if result.get("model") else False
                events = result.pop("_events", [])
                if args.events_output:
                    try:
                        with Path(args.events_output).open("a", encoding="utf-8") as event_file:
                            event_file.write(json.dumps({"pair_label": args.pair, "task": result["task"],
                                "repeat": result["repeat"], "session_id": result.get("session_id"),
                                "run_id": result.get("run_id"), "events": events}) + "\n")
                    except OSError:
                        result["events_archive_error"] = "Full event archive could not be saved"
                        invalid_metadata = True
                if manifest:
                    from scripts.cp3_experiment import attach_record
                    try:
                        verify_snapshot(manifest, Path(__file__).resolve().parents[1])
                        result = attach_record(manifest, result)
                    except ValueError as exc:
                        # Preserve a mismatched observation, but do not count it as valid evidence.
                        result.update({"pass": False, "manifest_error": str(exc)})
                        invalid_metadata = True
                file.write(json.dumps(result) + "\n")
                file.flush()
                passed += result["pass"]
                total += 1
                print(f"{result['task']} #{result['repeat']}: {'PASS' if result['pass'] else 'FAIL'} — {result['reason']}", flush=True)
    print(f"{passed}/{total} passed. Raw results: {output}")
    return campaign_exit(3 if invalid_metadata else (0 if passed == total else 1))


if __name__ == "__main__":
    raise SystemExit(main())
