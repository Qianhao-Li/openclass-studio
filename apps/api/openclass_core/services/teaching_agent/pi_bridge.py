"""Private stdio transport for one native Pi agent. Only the host calls models and tools."""
from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
from threading import Thread
from time import monotonic

from .budget import model_calls, tool_calls

SDK = "1.11.0"
_ENTRY = Path(__file__).with_name("agent.mjs")
_MAX_FRAME = 8 * 1024 * 1024


def _pump(stream, frames):
    try:
        while line := stream.readline(_MAX_FRAME + 1):
            if len(line) > _MAX_FRAME or not line.endswith(b"\n"):
                break
            frames.put(line)
    finally:
        frames.put(None)


def _receive(frames, work):
    # Only covers local Pi dispatch. The frozen adapter owns model timeouts.
    deadline = monotonic() + 20
    while monotonic() < deadline:
        try:
            line = frames.get(timeout=.25)
        except Empty:
            work.guard()
            continue
        if line:
            return json.loads(line)
        break
    raise RuntimeError("The Pi teaching worker disconnected. The last accepted draft is retained.")


def _send(stream, payload):
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(data) > _MAX_FRAME:
        raise ValueError("The teaching tool response is too large.")
    stream.write(data + b"\n")
    stream.flush()


def execute(work, adapter, instructions, predict):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Pi teaching requires Node.js.")
    # Explicit environment: no API keys, auth files, plugin paths or NODE_OPTIONS.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH") if k in os.environ}
    process = subprocess.Popen([node, str(_ENTRY)], cwd=_ENTRY.parent, env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frames = Queue()
    reader = Thread(target=_pump, args=(process.stdout, frames), daemon=True)
    reader.start()
    try:
        limit = model_calls()
        _send(process.stdin, {
            "model": {"provider": str(getattr(adapter, "provider", "openclass")),
                      "id": str(getattr(adapter, "model", "selected")), "api": "openclass"},
            "task": work.goal or work.target or "Complete the assigned task.",
            "instructions": instructions, "tools": work.definitions(), "turns": limit,
        })
        expected = {}
        while True:
            event = _receive(frames, work)
            work.guard()
            if event["type"] == "end":
                if (event.get("version") != SDK or event.get("round") != work.provider_calls
                        or process.wait(timeout=3) != 0):
                    raise RuntimeError("Pi teaching protocol mismatch.")
                return work.submission
            if event["type"] == "model":
                if (work.submission or work.stalled or work.provider_calls >= limit
                        or len(work.calls) >= tool_calls() or event["round"] != work.provider_calls + 1):
                    raise RuntimeError("Pi exceeded its assignment budget.")
                work.provider_calls += 1
                calls = predict(event["observations"])
                work.guard()
                if not calls or len(work.calls) + len(calls) > tool_calls():
                    raise RuntimeError("Tool batch exceeds the remaining assignment budget.")
                work.board_changes.clear()
                failed = False
                expected = {f"turn_{work.provider_calls}_{i}": c for i, c in enumerate(calls)}
                _send(process.stdin, calls)
            elif event["type"] == "tool":
                call = expected.pop(event["id"], None)
                if not call or event["name"] != call["name"] or event["name"] not in work.tools:
                    raise RuntimeError("Tool is outside the Pi assignment.")
                # Revalidate the original arguments, never grant access via SDK coercion.
                name, args = call["name"], call["args"]
                work.more_tools = bool(expected)
                # Independent lookups can still return useful results. A failed action
                # must never let a later write or submission commit only a suffix.
                lookup = name.startswith(("read_", "find_", "inspect_")) or name == "calculate"
                result = {"error": "previous_call_failed"} if failed and not lookup else work.act(name, args)
                failed = failed or bool(result.get("error"))
                if work.submission and expected:
                    raise ValueError("A final submission must be last in the batch.")
                observation = {"tool": name, "result": result}
                if name == "read_board" and isinstance(args, dict):
                    observation.update(query=args.get("query", ""), offset=args.get("offset", 0))
                if name == "calculate" and isinstance(args, dict):
                    observation["expression"] = args.get("expression")
                _send(process.stdin, {"observation": observation, "more": work.more_tools,
                    "closed": bool(work.submission or work.stalled or len(work.calls) >= tool_calls())})
            else:
                raise RuntimeError("Pi could not execute this teaching task.")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        reader.join(timeout=1)
        process.stdout.close()
        process.stdin.close()
