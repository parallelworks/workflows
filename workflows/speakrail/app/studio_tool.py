"""ask_studio: the live harness hands a spoken question to an ACTIVATE Studio's document library and gets the answer back
as an async tool result, in the shape of the harness's other background tools (claude_tool.py, frontier_tool.py):
{task_id} at once ("s1", "s2", ...), later {answer, task_id} (or {error, task_id}) inserted into the conversation;
task_status / cancel_task cover these tasks too.

The answer comes from a short tool loop: a model on the ACTIVATE AI gateway (STUDIO_MODEL) calls the Studio's MCP tools
(STUDIO_MCP_URL), which search and read the Studio's libraries. Only tools the Studio marks read-only are offered, so a
question can read the libraries and change nothing. The questions and answers of one live session are kept, so a
follow-up question has the earlier ones; reset_chat clears them.

Off unless STUDIO_MCP_URL and STUDIO_MODEL are set. The gateway key is STUDIO_API_KEY, else PW_API_KEY, never logged (a
workflow run's own PW_API_KEY is revoked when the run completes, so a service that outlives its run needs the first); the gateway is https://$PW_PLATFORM_HOST/api/openai/v1 unless STUDIO_GATEWAY_URL says otherwise. Each task's tool calls,
tokens and timing go to studio_tasks.jsonl in the session folder."""
from __future__ import annotations

import asyncio
import json
import os
import time

import aiohttp

from ..config import secret

STUDIO_TOOL = "ask_studio"
STUDIO_TOOL_SPEC = {
    "domain": "background_ai", "mode": "async", "args": {"question": "string", "context?": "string"},
    "arg_descriptions": {"question": "the question in full: the user's words with every detail they gave (names, dates, numbers)",
                         "context": "anything relevant from the conversation that the question itself doesn't say"},
    "description": "Ask Studio, the assistant over the user's document library. Studio searches and reads the user's own "
                   "documents (their company's records, projects, proposals, reports, notes) and answers from them, and it "
                   "remembers the earlier questions of this conversation. Use it whenever the user asks about something that "
                   "would be written in their documents or files, asks what their library says, or asks for Studio; follow-up "
                   "questions about its last answer go to it too. Async: returns a task_id at once; the result arrives later, "
                   "possibly while someone is talking. Report it in one to three sentences, say it came from Studio, never "
                   "read it verbatim, and don't add details it didn't give."}
FACT = "You can ask Studio, the assistant over the user's document library, about anything in their documents."
SYS = ("You answer questions for a voice assistant from the user's document library, which the tools search and read. "
       "The user is talking out loud; the assistant reads a short summary of your final answer to them, so speech "
       "recognition may have garbled a name: search for likely spellings. Search the library first (search_kb), read the "
       "files that look relevant when the search snippets are not enough (read_kb_file), and answer only from what the "
       "library says. Make your final answer one to four short plain sentences: the answer, then the document it came "
       "from by name when that helps. No markdown, lists, links, code or file paths. If the library does not cover the "
       "question, say so in one sentence.")
MAX_STEPS = int(os.environ.get("STUDIO_MAX_STEPS", "8"))     # model calls per question; the last one may not call tools
TIMEOUT_S = float(os.environ.get("STUDIO_TIMEOUT_S", "120"))
MAX_TOOL_CHARS = 8000                                        # of one tool result, as the model sees it
MAX_ANSWER_CHARS = 1500
KEEP_TURNS = 6                                               # earlier questions and answers a follow-up sees


def enabled() -> bool:
    return bool(os.environ.get("STUDIO_MCP_URL", "").strip() and os.environ.get("STUDIO_MODEL", "").strip())


def _gateway() -> str:
    url = os.environ.get("STUDIO_GATEWAY_URL", "").strip()
    if url: return url.rstrip("/")
    host = os.environ.get("PW_PLATFORM_HOST", "").strip().removeprefix("https://").rstrip("/")
    return f"https://{host}/api/openai/v1" if host else ""


class MCP:
    """the few JSON-RPC calls of MCP's streamable HTTP transport that a tool client needs"""

    def __init__(self, http: aiohttp.ClientSession, url: str, token: str = ""):
        self.http, self.url, self.session_id, self.n = http, url, None, 0
        self.headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                        **({"Authorization": f"Bearer {token}"} if token else {})}

    async def call(self, method: str, params: dict | None = None, notify: bool = False):
        self.n += 1
        msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({} if notify else {"id": self.n})}
        headers = {**self.headers, **({"Mcp-Session-Id": self.session_id} if self.session_id else {})}
        async with self.http.post(self.url, json=msg, headers=headers) as r:
            self.session_id = r.headers.get("Mcp-Session-Id") or self.session_id
            text = await r.text()
            if notify: return None
            if r.status != 200: raise RuntimeError(f"studio {method} {r.status}: {text[:200]}")
            if "text/event-stream" in r.headers.get("Content-Type", ""):
                for line in text.splitlines():
                    if line.startswith("data:"):
                        d = json.loads(line[5:])
                        if d.get("id") == self.n: break
                else:
                    raise RuntimeError(f"studio {method}: no answer in the event stream")
            else:
                d = json.loads(text)
            if "error" in d: raise RuntimeError(f"studio {method}: {str(d['error'].get('message', d['error']))[:200]}")
            return d.get("result") or {}

    async def open(self):
        await self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "speakrail-studio", "version": "1"}})
        await self.call("notifications/initialized", notify=True)

    async def tools(self) -> list[dict]:
        listed = (await self.call("tools/list")).get("tools") or []
        return [t for t in listed if (t.get("annotations") or {}).get("readOnlyHint") is True]

    async def run(self, name: str, args: dict) -> str:
        r = await self.call("tools/call", {"name": name, "arguments": args})
        text = "\n".join(c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text").strip()
        if r.get("isError"): text = "error: " + (text or "the tool failed")
        return text[:MAX_TOOL_CHARS] + (" [cut]" if len(text) > MAX_TOOL_CHARS else "")


class StudioTasks:
    """background ask_studio questions of one live session; on_done(task_id, result) is called on the event loop"""

    def __init__(self, on_done, log_dir=None):
        self.on_done, self.log_dir = on_done, log_dir
        self.mcp_url, self.model = os.environ["STUDIO_MCP_URL"].strip(), os.environ["STUDIO_MODEL"].strip()
        self.tasks: dict[str, dict] = {}
        self.turns: list[dict] = []                  # earlier {"role", "content"} pairs, for follow-up questions
        self.n = 0

    def start(self, question: str, context: str = "", conversation: str = "") -> str:
        self.n += 1; tid = f"s{self.n}"
        user = question.strip()
        if context: user += "\n\nContext: " + context.strip()
        if conversation: user += "\n\nThe spoken conversation so far (speech recognition, may contain errors):\n" + conversation
        self.tasks[tid] = {"task_id": tid, "kind": STUDIO_TOOL, "status": "running", "t0": time.monotonic(),
                           "question": question, "aio": None}
        self.tasks[tid]["aio"] = asyncio.ensure_future(self._run(tid, question.strip(), user))
        return tid

    async def _run(self, tid, question, user):
        t = self.tasks[tid]
        rec = {"task_id": tid, "question": question, "model": self.model, "t_start": time.time(), "steps": []}
        try:
            result = await asyncio.wait_for(self._answer(tid, question, user, rec), TIMEOUT_S)
        except asyncio.CancelledError:
            t["status"] = "cancelled"; rec.update(cancelled=True); self._log(rec); raise
        except asyncio.TimeoutError:
            result = {"task_id": tid, "error": "timed out"}
        except Exception as e:                                      # noqa: BLE001 -- the conversation goes on
            result = {"task_id": tid, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        t["status"] = "failed" if "error" in result else "done"; t["elapsed_s"] = round(time.monotonic() - t["t0"], 1)
        rec.update(result=result, elapsed_s=t["elapsed_s"]); self._log(rec)
        self.on_done(tid, result)

    async def _answer(self, tid, question, user, rec):
        gateway, key = _gateway(), secret("STUDIO_API_KEY") or secret("PW_API_KEY")
        if not gateway or not key:
            return {"task_id": tid, "error": "no ACTIVATE gateway or key (PW_PLATFORM_HOST, STUDIO_API_KEY)"}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as http:
            mcp = MCP(http, self.mcp_url, secret("STUDIO_MCP_TOKEN"))
            await mcp.open()
            tools = await mcp.tools()
            decls = [{"type": "function", "function": {"name": x["name"], "description": x.get("description", "")[:1500],
                                                       "parameters": x.get("inputSchema") or {"type": "object", "properties": {}}}}
                     for x in tools]
            names = {x["name"] for x in tools}
            sys_text = SYS + " Today's date is " + time.strftime("%Y-%m-%d") + "."
            messages = [{"role": "system", "content": sys_text}, *self.turns, {"role": "user", "content": user}]
            usage = {"prompt_tokens": 0, "completion_tokens": 0}
            for step in range(MAX_STEPS):
                body = {"model": self.model, "messages": messages}
                if decls and step < MAX_STEPS - 1: body.update(tools=decls, tool_choice="auto")
                t_call = time.monotonic()
                async with http.post(gateway + "/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"}) as r:
                    txt = await r.text()
                    if r.status != 200: raise RuntimeError(f"gateway {r.status}: {txt[:200]}")
                d = json.loads(txt); msg = d["choices"][0]["message"]; u = d.get("usage") or {}
                for k in usage: usage[k] += u.get(k) or 0
                calls = msg.get("tool_calls") or []
                rec["steps"].append({"model_ms": round((time.monotonic() - t_call) * 1000), "tools": [c["function"]["name"] for c in calls]})
                if not calls:
                    text = (msg.get("content") or "").strip()
                    rec.update(usage)
                    if not text: return {"task_id": tid, "error": "no answer (" + str(d["choices"][0].get("finish_reason")) + ")"}
                    self.turns = (self.turns + [{"role": "user", "content": question}, {"role": "assistant", "content": text}])[-2 * KEEP_TURNS:]
                    return {"task_id": tid, "answer": text[:MAX_ANSWER_CHARS]}
                messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
                for c in calls:
                    name = c["function"]["name"]
                    try:
                        args = json.loads(c["function"].get("arguments") or "{}")
                        out = await mcp.run(name, args) if name in names else f"error: no tool named {name}"
                    except Exception as e:                          # noqa: BLE001 -- the model sees the failure and goes on
                        out = f"error: {type(e).__name__}: {str(e)[:200]}"
                    rec["steps"][-1].setdefault("args", []).append(c["function"].get("arguments", "")[:300])
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": out or "(empty)"})
            rec.update(usage)
            return {"task_id": tid, "error": "no answer after the step limit"}

    def _log(self, rec):
        if not self.log_dir: return
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(os.path.join(self.log_dir, "studio_tasks.jsonl"), "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def status_list(self):
        now = time.monotonic()
        return [{"task_id": t["task_id"], "kind": t["kind"], "status": t["status"],
                 "elapsed_s": t.get("elapsed_s", round(now - t["t0"]))} for t in self.tasks.values()]

    def cancel(self, task_id: str) -> dict:
        t = self.tasks.get(str(task_id))
        if t is None: return {"error": "not found"}
        if t["status"] != "running": return {"error": "already done"}
        t["aio"].cancel(); t["status"] = "cancelled"
        return {"ok": True}

    def reset(self):
        """reset_chat: the next question starts without the earlier ones (running tasks finish and still report)"""
        self.turns = []

    def close(self):
        for t in self.tasks.values():
            if t["status"] == "running" and t["aio"]: t["aio"].cancel()
