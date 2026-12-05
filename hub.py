#!/usr/bin/env python3
"""
Agent Hub · 一个群聊，所有 AI
================================

两种模式：

  群聊模式   你 @ 谁，谁回答。问所有人，就并行各答一份。
  主持模式   你只跟「主持人」说话。他把活拆开派给手下，
             手下之间通过**真实文件**交接，最后主持人汇总回你。

为什么是「真交流」而不是「调 API 对话」
------------------------------------
    调 API：你得到两段文字互相引用，中间没有工具、没有文件、没有执行。
    这里：  每个成员是一个真进程 —— 有自己的工具、自己的上下文、
            自己的 shell。它们共用一个工作目录，
            A 写的文件 B 能直接读、能改、能跑。
            交接的不是字符串，是磁盘上的东西。

支持的成员
----------
    内置 15+ 个：codex / claude / opencode / qwen / codebuddy / gemini
                / cursor-agent / copilot / aider / crush / goose / amp
                / droid / iflow / openclaw / sgpt / tgpt / llm
    之外的任何东西：写进 ~/.agent-hub/agents.json 就能加，
                   只要它支持「问一句、答一段」的命令行调用。

用法
----
    python3 hub.py                    起服务，自动开浏览器
    python3 hub.py --port 8790
    python3 hub.py --list             列出检测到的成员
    python3 hub.py --init-config      生成 agents.json 模板
    python3 hub.py --host opencode    指定主持人

安全
----
    只监听 127.0.0.1。命令走参数列表不走 shell。
    每条命令有超时，卡住的会被杀。工作目录限制在 ~/.agent-hub/runs 里。
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web", "index.html")
HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".agent-hub")
RUNS_DIR = os.path.join(STATE, "runs")
CONF_PATH = os.path.join(STATE, "agents.json")

# ---------------------------------------------------------------- 成员清单
# cmd 里 {prompt} 会被替换成问题。没有占位符就把问题追加到末尾。
BUILTIN = {
    "codex": {
        "label": "Codex", "color": "#5cffbe",
        "cmd": ["codex", "exec", "-s", "workspace-write",
                "--skip-git-repo-check", "{prompt}"],
        "tags": ["代码", "工具"], "note": "OpenAI Codex CLI",
    },
    "claude": {
        "label": "Claude", "color": "#ffb27a",
        "cmd": ["claude", "-p", "{prompt}"],
        "tags": ["代码", "写作", "长文本"], "note": "Claude Code",
    },
    "opencode": {
        "label": "OpenCode", "color": "#7ea6ff",
        "cmd": ["opencode", "run", "{prompt}"],
        "tags": ["代码", "可换模型"], "note": "OpenCode，模型可换",
    },
    "qwen": {
        "label": "Qwen", "color": "#c58bff",
        "cmd": ["qwen", "-p", "{prompt}"],
        "tags": ["代码", "中文"], "note": "Qwen Code",
    },
    "codebuddy": {
        "label": "CodeBuddy", "color": "#ffd24a",
        "cmd": ["codebuddy", "-p", "{prompt}"],
        "tags": ["代码"], "note": "腾讯 CodeBuddy",
    },
    "gemini": {
        "label": "Gemini", "color": "#8ab4f8",
        "cmd": ["gemini", "-p", "{prompt}"],
        "tags": ["通用", "长文本"], "note": "Google Gemini CLI",
    },
    "cursor-agent": {
        "label": "Cursor Agent", "color": "#b0b8c4",
        "cmd": ["cursor-agent", "-p", "{prompt}"],
        "tags": ["代码"], "note": "Cursor 命令行",
    },
    "copilot": {
        "label": "Copilot", "color": "#9ad0f5",
        "cmd": ["copilot", "-p", "{prompt}"],
        "tags": ["代码"], "note": "GitHub Copilot CLI",
    },
    "aider": {
        "label": "Aider", "color": "#f0a3c8",
        "cmd": ["aider", "--message", "{prompt}", "--yes", "--no-auto-commits"],
        "tags": ["代码", "改文件"], "note": "Aider，擅长改代码",
    },
    "crush": {
        "label": "Crush", "color": "#a0e0a0",
        "cmd": ["crush", "run", "{prompt}"],
        "tags": ["代码"], "note": "Charm Crush",
    },
    "goose": {
        "label": "Goose", "color": "#d0c090",
        "cmd": ["goose", "run", "-t", "{prompt}"],
        "tags": ["代码", "工具"], "note": "Block Goose",
    },
    "amp": {
        "label": "Amp", "color": "#ff9a76",
        "cmd": ["amp", "-x", "{prompt}"],
        "tags": ["代码"], "note": "Sourcegraph Amp",
    },
    "droid": {
        "label": "Droid", "color": "#9fb4ff",
        "cmd": ["droid", "exec", "{prompt}"],
        "tags": ["代码"], "note": "Factory Droid",
    },
    "iflow": {
        "label": "iFlow", "color": "#7fd6d6",
        "cmd": ["iflow", "-p", "{prompt}"],
        "tags": ["代码", "中文"], "note": "心流 iFlow",
    },
    "openclaw": {
        "label": "OpenClaw", "color": "#ff8f8f",
        "cmd": ["openclaw", "run", "{prompt}"],
        "tags": ["通用"], "note": "OpenClaw",
    },
    "autoglm": {
        "label": "AutoGLM", "color": "#ff9ecf",
        "cmd": ["autoglm", "run", "--task", "{prompt}",
                "--auto-approve", "true", "--timeout", "600"],
        "tags": ["浏览器", "会点网页"], "note": "豆包浏览器代理，能真的开网页干活",
        "timeout": 660,
    },
    "sgpt": {
        "label": "ShellGPT", "color": "#c0c0c0",
        "cmd": ["sgpt", "{prompt}"],
        "tags": ["通用", "纯问答"], "note": "ShellGPT",
    },
    "tgpt": {
        "label": "tgpt", "color": "#b0b0b0",
        "cmd": ["tgpt", "-q", "{prompt}"],
        "tags": ["通用", "纯问答"], "note": "tgpt",
    },
    "llm": {
        "label": "llm", "color": "#a8a8a8",
        "cmd": ["llm", "{prompt}"],
        "tags": ["通用", "纯问答"], "note": "Simon Willison 的 llm",
    },
}

DEFAULT_TIMEOUT = 600

# 同名软件的常见别名 —— 不同发行版/版本，二进制名会变
ALIASES = {
    "codex": ["codex", "codex-cli"],
    "claude": ["claude", "claude-code"],
    "opencode": ["opencode", "oc"],
    "qwen": ["qwen", "qwen-code", "qwencli"],
    "codebuddy": ["codebuddy", "tencent-codebuddy", "codebuddy-cli"],
    "cursor-agent": ["cursor-agent", "cursor"],
    "copilot": ["copilot", "gh-copilot", "github-copilot"],
    "gemini": ["gemini", "gemini-cli"],
    "iflow": ["iflow", "iflow-cli"],
    "openclaw": ["openclaw", "claw"],
    "autoglm": ["autoglm"],
    "aider": ["aider", "aider-chat"],
    "goose": ["goose"],
    "crush": ["crush"],
    "amp": ["amp"],
    "droid": ["droid", "factory-droid"],
    "sgpt": ["sgpt", "shell-gpt"],
    "tgpt": ["tgpt"],
    "llm": ["llm"],
}



ENV = dict(os.environ)
ENV["PATH"] = ":".join([
    ENV.get("PATH", ""),
    "/opt/homebrew/bin",
    "/usr/local/bin",
    os.path.expanduser("~/.opencode/bin"),
    os.path.expanduser("~/.local/bin"),
    os.path.expanduser("~/.cargo/bin"),
])
# 让子进程不去碰交互式提示（有些 CLI 会因此卡住）
ENV.setdefault("CI", "1")


# ---------------------------------------------------------------- 配置加载
def load_agents():
    """内置清单 + 用户自己的 agents.json。"""
    agents = {k: dict(v) for k, v in BUILTIN.items()}
    if os.path.exists(CONF_PATH):
        try:
            with open(CONF_PATH, "r", encoding="utf-8") as f:
                user = json.load(f)
            for key, val in user.items():
                if key.startswith("_") or not isinstance(val, dict):
                    continue
                base = agents.get(key, {})
                merged = dict(base)
                merged.update(val)
                merged.setdefault("label", key)
                merged.setdefault("color", "#9aa0a6")
                merged.setdefault("note", "")
                merged.setdefault("tags", [])
                merged.setdefault("timeout", DEFAULT_TIMEOUT)
                agents[key] = merged
        except Exception as e:
            sys.stderr.write(f"读 agents.json 失败（忽略）：{e}\n")
    for cfg in agents.values():
        cfg.setdefault("timeout", DEFAULT_TIMEOUT)
        cfg.setdefault("tags", [])
        cfg.setdefault("color", "#9aa0a6")
        cfg.setdefault("label", "?")
        cfg.setdefault("note", "")
    return agents


AGENTS = load_agents()


def resolve(key):
    """找到这个成员真正能执行的路径（认别名）。"""
    cfg = AGENTS.get(key)
    if not cfg or not cfg.get("cmd"):
        return None
    exe = cfg["cmd"][0]
    for name in [exe] + ALIASES.get(key, []):
        hit = shutil.which(name, path=ENV["PATH"])
        if hit:
            return hit
    return None


def available():
    """检测哪些成员的命令真的在 PATH 里。"""
    return [k for k in AGENTS if resolve(k)]



# ---------------------------------------------------------------- 找新成员
SCAN_HINT = ("gpt", "llm", "claude", "codex", "gemini", "qwen", "deepseek",
             "kimi", "mimo", "copilot", "cursor", "aider", "ollama", "llama",
             "glm", "autoglm", "agent", "-ai", "ai-")


def scan_unknown():
    """扫 PATH 里那些像 AI 命令行工具、但还没在清单里的东西。"""
    # 只扫用户级安装目录 —— 系统目录里全叫 *Agent 的守护进程，扫出来全是噪音
    user_dirs = [
        "/opt/homebrew/bin", "/usr/local/bin",
        os.path.expanduser("~/.local/bin"),
        os.path.expanduser("~/.opencode/bin"),
        os.path.expanduser("~/.cargo/bin"),
        os.path.expanduser("~/.bun/bin"),
        os.path.expanduser("~/.npm-global/bin"),
        os.path.expanduser("~/.deno/bin"),
        os.path.expanduser("~/bin"), os.path.expanduser("~/.bin"),
        os.path.expanduser("~/go/bin"),
        os.path.expanduser("~/.dsh/bin"),
        os.path.expanduser("~/.claude/local"),
        os.path.expanduser("~/.codex/bin"),
    ]
    seen, hits = set(), []
    dirs = [d for d in user_dirs if os.path.isdir(d)]
    for d in dirs:
        try:
            names = os.listdir(d)
        except Exception:
            continue
        for name in names:
            if name in seen or name.startswith("."):
                continue
            seen.add(name)
            low = name.lower()
            if not any(h in low for h in SCAN_HINT):
                continue
            full = os.path.join(d, name)
            if not (os.path.isfile(full) and os.access(full, os.X_OK)):
                continue
            if name in AGENTS:
                continue
            if any(x in low for x in ("ssh", "gpg", "kernel", "ble", "keychain",
                                      "docker-cred", "osascript", "npm-", "pip")):
                continue
            hits.append((name, full))
    hits.sort()
    return hits

# ---------------------------------------------------------------- 跑一条命令
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")

NOISE = (
    "> build ·", "tokens used", "Total cost", "Total duration",
)


def clean_output(raw):
    txt = ANSI.sub("", raw or "")
    keep = []
    for line in txt.splitlines():
        s = line.rstrip()
        st = s.strip()
        if st == "":
            keep.append("")
            continue
        if any(st.startswith(n) for n in NOISE):
            continue
        if re.fullmatch(r"[\d,]+", st):
            continue
        keep.append(s)
    # 压掉多余空行
    out, blank = [], 0
    for line in keep:
        if line.strip() == "":
            blank += 1
            if blank > 1:
                continue
        else:
            blank = 0
        out.append(line)
    return "\n".join(out).strip()


def run_member(key, prompt, cwd=None, timeout=None):
    """跑一次，返回 {reply, ms, error, cmd}。"""
    cfg = AGENTS.get(key)
    if not cfg:
        return {"reply": "", "ms": 0, "error": f"未知成员：{key}"}

    real = resolve(key)
    base = list(cfg["cmd"])
    if real:
        base[0] = real
    parts = []
    hit = False
    for a in base:
        if "{prompt}" in a:
            parts.append(a.replace("{prompt}", prompt))
            hit = True
        else:
            parts.append(a)
    if not hit:
        parts.append(prompt)

    t0 = time.time()
    try:
        p = subprocess.run(
            parts, capture_output=True, text=True,
            timeout=timeout or cfg["timeout"], env=ENV,
            cwd=cwd or HOME,
            stdin=subprocess.DEVNULL,
        )
        ms = int((time.time() - t0) * 1000)
        out = clean_output(p.stdout)
        err = clean_output(p.stderr)
        if not out and err:
            return {"reply": "", "ms": ms, "error": err[:800],
                    "cmd": " ".join(parts[:2])}
        return {"reply": out, "ms": ms, "cmd": " ".join(parts[:2])}
    except subprocess.TimeoutExpired:
        return {"reply": "", "ms": int((time.time() - t0) * 1000),
                "error": f"超时（{timeout or cfg['timeout']} 秒）"}
    except FileNotFoundError:
        return {"reply": "", "ms": 0, "error": "命令不存在，没装或不在 PATH"}
    except Exception as e:
        return {"reply": "", "ms": 0, "error": str(e)}


def build_prompt(question, history, limit=6):
    """群聊模式：把最近的对话拼进去当上下文。"""
    if not history:
        return question
    lines = []
    for m in history[-limit:]:
        text = (m.get("text") or "").strip()
        if not text:
            continue
        lines.append(f"[{m.get('who', '?')}] {text[:400]}")
    if not lines:
        return question
    return ("以下是之前的对话，供你参考上下文：\n" + "\n".join(lines) +
            f"\n\n现在回答这个问题：\n{question}")


# ---------------------------------------------------------------- 主持模式
RUNS = {}
RUNS_LOCK = threading.Lock()


def _set(run_id, **kw):
    with RUNS_LOCK:
        if run_id in RUNS:
            RUNS[run_id].update(kw)
            RUNS[run_id]["updated"] = time.time()


def _step_update(run_id, sid, **kw):
    with RUNS_LOCK:
        run = RUNS.get(run_id)
        if not run:
            return
        for s in run["steps"]:
            if s["id"] == sid:
                s.update(kw)
                break
        run["updated"] = time.time()


def _extract_json(text):
    """从回复里抠出 JSON 对象，容忍 ```json 包裹和前后废话。"""
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    for candidate in (t, ):
        try:
            return json.loads(candidate)
        except Exception:
            pass
    # 找第一个 { 到最后一个 }
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        chunk = t[i:j + 1]
        try:
            return json.loads(chunk)
        except Exception:
            # 去掉尾逗号再试
            chunk2 = re.sub(r",\s*([}\]])", r"\1", chunk)
            try:
                return json.loads(chunk2)
            except Exception:
                return None
    return None


def _plan_prompt(question, members, host_label):
    lines = []
    for k in members:
        c = AGENTS[k]
        tag = "、".join(c.get("tags") or [])
        lines.append(f"- {k}（{c['label']}）：{c.get('note', '')}"
                     + (f"｜擅长：{tag}" if tag else ""))
    joined = "\n".join(lines)
    return f"""你是这个 AI 团队的负责人，你叫 {host_label}。
你的团队由下面这些 AI 成员组成，每个成员都是一个能独立干活的 Agent（有自己的工具、能读写文件、能跑命令）：

{joined}

用户的需求是：
{question}

请把这件事拆成 1 到 5 个子任务，派给上面的成员。
规则：
1. 只能派给列表里的成员，用列表里的英文 key。
2. 每个任务必须自包含 —— 拿到任务的人看不到你和用户的完整对话，所以任务描述里要把需要的信息都写清楚。
3. 能不拆就不拆；任务之间有先后依赖就写进 depends。
4. 简单的、你自己能一句话答完的事，就不要拆，tasks 给空数组。

只输出一个 JSON，不要任何解释、不要 markdown 代码块以外的文字。格式：

{{"reasoning":"一句话说明你怎么拆的","tasks":[{{"id":"t1","to":"成员key","task":"完整任务描述","depends":[]}}],"reply":"如果不需要拆，直接把你给用户的答复写在这里，否则留空"}}

现在只输出 JSON。"""


def _task_prompt(question, task, tid, upstream, my_label):
    up = ""
    if upstream:
        chunks = []
        for uid, uagent, ufile, utext in upstream:
            body = utext if len(utext) <= 4000 else utext[:4000] + "\n…（已截断）"
            chunks.append(
                f"--- 上游任务 {uid}（由 {AGENTS[uagent]['label']} 完成，文件 {ufile}）---\n{body}")
        up = ("\n上游成员的产出如下（这些内容也已经写成文件放在当前目录，"
              "你可以用自己的工具直接读、直接改、直接跑）：\n" + "\n\n".join(chunks) + "\n")
    return f"""你是 {my_label}，正在一个多 AI 协作团队里工作。你不是在跟用户聊天，你在完成团队分给你的一个具体任务。

用户最初的需求：
{question}
{up}
你的任务（编号 {tid}）：
{task}

要求：
- 直接干活，给出实际产出（代码、方案、文字都行），不要复述任务、不要客套。
- 你的产出会被保存成文件 {tid.upper()}.md，交给下游成员看。
- 如果当前目录里有上游留下的文件，需要就自己读。
- 不要问问题，没有人在线回答你，按最合理的理解直接做。"""


def _summary_prompt(question, results):
    parts = []
    for r in results:
        body = r["text"] if len(r["text"]) <= 5000 else r["text"][:5000] + "\n…（已截断）"
        parts.append(f"=== {r['id']} · {AGENTS[r['agent']]['label']} ===\n{body}")
    return f"""你是团队负责人。你刚才把用户的需求拆给了成员，他们的真实产出如下：

用户的需求：
{question}

成员产出：
{chr(10).join(parts)}

现在给用户一个最终答复：
- 直接给结论和成品，不要说"以下是汇总"这类废话。
- 成员做对的部分整合成一个东西，不要罗列谁说了什么。
- 成员之间如果有冲突或明显做错的地方，指出并给出你判断的正确版本。
- 如果任务没完成，说清楚卡在哪。"""



def normalize_tasks(tasks, members, host):
    """把主持人给的原始计划归一化成可执行的步骤表。

    主持人不一定按我们的字段名写（depends / depends_on / deps / 依赖都有），
    也不一定给 id，所以这里全部兜住。
    """
    ids = [str(t.get("id") or f"t{i + 1}") for i, t in enumerate(tasks)]
    norm = []
    for i, t in enumerate(tasks):
        tid = ids[i]
        to = str(t.get("to") or "")
        if to not in members:
            to = host
        dep = None
        for key in ("depends", "depends_on", "deps", "after", "依赖", "dep"):
            if key in t:
                dep = t[key]
                break
        if isinstance(dep, str):
            dep = [x for x in re.split(r"[,，\s]+", dep) if x]
        if not isinstance(dep, list):
            dep = []
        dep = [str(d) for d in dep if str(d) in ids and str(d) != tid]
        norm.append({"id": tid, "to": to,
                     "task": str(t.get("task") or "").strip(),
                     "depends": dep})
    return norm


def orchestrate(question, host, members):
    run_id = uuid.uuid4().hex[:8]
    steps = []
    with RUNS_LOCK:
        RUNS[run_id] = {
            "id": run_id, "question": question, "host": host,
            "members": members, "status": "planning", "steps": steps,
            "final": "", "reasoning": "", "started": time.time(),
            "updated": time.time(), "error": "", "dir": "",
        }
    threading.Thread(target=_orchestrate,
                     args=(run_id, question, host, members),
                     daemon=True).start()
    return run_id


def _orchestrate(run_id, question, host, members):
    rundir = os.path.join(RUNS_DIR, run_id)
    os.makedirs(rundir, exist_ok=True)
    _set(run_id, dir=rundir)

    # ① 主持人拆任务
    plan_raw = run_member(host, _plan_prompt(question, members, AGENTS[host]["label"]),
                          cwd=rundir)
    if plan_raw.get("error"):
        _set(run_id, status="failed", error="主持人没回应：" + plan_raw["error"])
        return

    try:
        with open(os.path.join(rundir, "plan.raw.txt"), "w", encoding="utf-8") as f:
            f.write(plan_raw["reply"])
    except Exception:
        pass
    plan = _extract_json(plan_raw["reply"])
    if not isinstance(plan, dict):
        # 主持人没按格式来：把它的话当最终答复
        _set(run_id, status="done", final=plan_raw["reply"],
             reasoning="（主持人直接回答，没有拆任务）")
        _save_snapshot(run_id)
        return

    tasks = plan.get("tasks") or []
    if not isinstance(tasks, list):
        tasks = []
    tasks = [t for t in tasks if isinstance(t, dict) and t.get("to")]
    _set(run_id, reasoning=plan.get("reasoning") or "")
    if not tasks:
        _set(run_id, status="done",
             final=(plan.get("reply") or plan_raw["reply"]).strip())
        _save_snapshot(run_id)
        return

    # 建步骤
    norm = normalize_tasks(tasks, members, host)
    with RUNS_LOCK:
        RUNS[run_id]["steps"] = [
            {"id": n["id"], "agent": n["to"], "task": n["task"],
             "depends": n["depends"], "status": "wait", "text": "",
             "ms": 0, "error": "", "file": n["id"].upper() + ".md"}
            for n in norm
        ]
    _set(run_id, status="running")

    # ② 按依赖跑
    done = {}
    pending = list(norm)
    results = []
    guard = 0
    while pending and guard < 200:
        guard += 1
        ready = [t for t in pending
                 if all(d in done for d in t["depends"])]
        if not ready:
            ready = [pending[0]]        # 依赖写错/成环，强行推进

        threads = []

        def work(t):
            tid = t["id"]
            upstream = []
            for d in t["depends"]:
                if d in done:
                    r = done[d]
                    upstream.append((d, r["agent"], r["file"], r["text"]))
            _step_update(run_id, tid, status="run")
            res = run_member(
                t["to"],
                _task_prompt(question, t["task"], tid, upstream,
                             AGENTS[t["to"]]["label"]),
                cwd=rundir)
            fname = tid.upper() + ".md"
            text = res.get("reply") or ""
            if text:
                try:
                    with open(os.path.join(rundir, fname), "w",
                              encoding="utf-8") as f:
                        f.write(f"# {tid} · {AGENTS[t['to']]['label']}\n\n"
                                f"## 任务\n{t['task']}\n\n## 产出\n{text}\n")
                except Exception:
                    pass
            record = {"id": tid, "agent": t["to"], "file": fname,
                      "text": text, "error": res.get("error", "")}
            done[tid] = record
            results.append(record)
            _step_update(run_id, tid,
                         status="done" if text else "failed",
                         text=text[:20000],
                         error=res.get("error", "")[:500],
                         ms=res.get("ms", 0))
            try:
                with open(os.path.join(rundir, "board.json"), "w",
                          encoding="utf-8") as f:
                    json.dump({"question": question,
                               "tasks": [{"id": r["id"], "agent": r["agent"],
                                          "file": r["file"]} for r in results],
                               "done": list(done.keys())},
                              f, ensure_ascii=False, indent=2)
            except Exception:
                pass
            _save_snapshot(run_id)

        # 同一个成员一轮只跑一个任务，其余留到下一轮
        seen_agents, batch = set(), []
        for t in ready:
            if t["to"] in seen_agents:
                continue
            seen_agents.add(t["to"])
            batch.append(t)
        ready = batch
        for t in ready:
            th = threading.Thread(target=work, args=(t,), daemon=True)
            th.start()
            threads.append(th)
        for th in threads:
            th.join()
        pending = [t for t in pending if t["id"] not in done]

    # ③ 主持人汇总
    ok = [r for r in results if r["text"]]
    if not ok:
        _set(run_id, status="failed",
             error="所有成员都没产出。可能都没登录或都超时了。")
        return
    _set(run_id, status="summarizing")
    final = run_member(host, _summary_prompt(question, ok), cwd=rundir)
    if final.get("error") and not final.get("reply"):
        body = "\n\n".join(f"=== {r['id']} · {AGENTS[r['agent']]['label']} ===\n{r['text']}"
                           for r in ok)
        _set(run_id, status="done",
             final="（主持人汇总失败，下面是成员原始产出）\n\n" + body)
        _save_snapshot(run_id)
        return
    try:
        with open(os.path.join(rundir, "FINAL.md"), "w", encoding="utf-8") as f:
            f.write(final["reply"])
    except Exception:
        pass
    _set(run_id, status="done", final=final["reply"])
    _save_snapshot(run_id)


def _save_snapshot(run_id):
    """把整份运行状态写盘 —— 重启后能原样恢复，不用去解析 markdown。"""
    with RUNS_LOCK:
        run = RUNS.get(run_id)
        if not run or not run.get("dir"):
            return
        payload = json.loads(json.dumps(run))
    try:
        with open(os.path.join(payload["dir"], "run.json"), "w",
                  encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception:
        pass


def load_run_from_disk(rid):
    """内存里没有就从磁盘恢复 —— 服务重启后历史任务还得能看。"""
    if not rid or not re.fullmatch(r"[0-9a-f]{6,16}", rid):
        return None
    rundir = os.path.join(RUNS_DIR, rid)
    if not os.path.isdir(rundir):
        return None

    snap_path = os.path.join(rundir, "run.json")
    if os.path.exists(snap_path):
        try:
            with open(snap_path, "r", encoding="utf-8") as f:
                snap = json.load(f)
            snap["from_disk"] = True
            snap["dir"] = rundir
            return snap
        except Exception:
            pass

    def read(name):
        try:
            with open(os.path.join(rundir, name), "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            return ""

    board = {}
    try:
        board = json.loads(read("board.json") or "{}")
    except Exception:
        pass

    plan = {}
    raw = read("plan.raw.txt")
    if raw:
        plan = _extract_json(raw) or {}

    question = board.get("question") or ""
    steps = []
    for i, t in enumerate(board.get("tasks") or []):
        tid = t.get("id") or f"t{i + 1}"
        body = read(str(tid).upper() + ".md")
        # md 里是「# t1 · 名字 / ## 任务 / ## 产出」，把产出切出来
        text = ""
        if "## 产出" in body:
            text = body.split("## 产出", 1)[1].lstrip("\n")
        taskdesc = ""
        if "## 任务" in body:
            taskdesc = body.split("## 任务", 1)[1].split("## 产出", 1)[0].strip()
        steps.append({"id": tid, "agent": t.get("agent") or "",
                      "task": taskdesc, "depends": [], "status": "done",
                      "text": text, "ms": 0, "error": "",
                      "file": str(tid).upper() + ".md"})
    if not steps:
        return None

    # 依赖从原始计划里补回来
    byid = {str(t.get("id")): t for t in (plan.get("tasks") or []) if t.get("id")}
    for st in steps:
        src = byid.get(st["id"]) or {}
        st["depends"] = [str(d) for d in (src.get("depends") or [])
                         if isinstance(src.get("depends"), list)] if src else []

    hosts = {st["agent"] for st in steps}
    host = ""
    for k in ("claude", "codex", "opencode", "qwen"):
        if k in hosts:
            host = k
            break
    host = host or (steps[0]["agent"] if steps else "")

    mtime = os.path.getmtime(os.path.join(rundir, "board.json")) if os.path.exists(
        os.path.join(rundir, "board.json")) else os.path.getmtime(rundir)
    return {
        "id": rid, "question": question, "host": host,
        "members": sorted(hosts), "status": "done", "steps": steps,
        "final": read("FINAL.md"), "reasoning": plan.get("reasoning") or "",
        "started": mtime, "updated": mtime, "error": "", "dir": rundir,
        "from_disk": True,
    }


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "AgentHub/2.0"

    def log_message(self, fmt, *args):
        if args and str(args[1]).startswith(("4", "5")):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)

        if path in ("/", "/index.html"):
            try:
                with open(WEB, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(500, "找不到 web/index.html")
            return

        if path == "/api/agents":
            self._json({
                "available": available(),
                "all": {k: {"label": v["label"], "color": v["color"],
                            "note": v["note"], "tags": v["tags"]}
                        for k, v in AGENTS.items()},
                "config": CONF_PATH,
            })
            return

        if path == "/api/run":
            rid = (qs.get("id") or [""])[0]
            with RUNS_LOCK:
                run = RUNS.get(rid)
                snap = json.loads(json.dumps(run)) if run else None
            if not snap:
                snap = load_run_from_disk(rid)
            if not snap:
                self._json({"error": "没有这个任务"}, 404)
            else:
                self._json(snap)
            return

        if path == "/api/runs":
            with RUNS_LOCK:
                items = [{"id": r["id"], "question": r["question"][:80],
                          "status": r["status"],
                          "started": r["started"]}
                         for r in RUNS.values()]
            known = {i["id"] for i in items}
            try:
                for name in os.listdir(RUNS_DIR):
                    full = os.path.join(RUNS_DIR, name)
                    if not os.path.isdir(full) or name in known:
                        continue
                    d = load_run_from_disk(name)
                    if d:
                        items.append({"id": d["id"],
                                      "question": (d["question"] or "")[:80],
                                      "status": d["status"],
                                      "started": d["started"]})
            except Exception:
                pass
            items.sort(key=lambda x: -x["started"])
            self._json({"runs": items[:30]})
            return

        self._send(404, "not found")

    def do_POST(self):
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except Exception:
            self._json({"error": "请求格式不对"}, 400)
            return

        if path == "/api/ask":
            key = body.get("agent", "")
            q = (body.get("text") or "").strip()
            if not q:
                self._json({"error": "问题不能为空"}, 400)
                return
            r = run_member(key, build_prompt(q, body.get("history") or []))
            r["agent"] = key
            self._json(r)
            return

        if path == "/api/orchestrate":
            q = (body.get("text") or "").strip()
            host = body.get("host") or ""
            members = body.get("members") or []
            if not q:
                self._json({"error": "说点什么"}, 400)
                return
            up = available()
            if host not in up:
                host = up[0] if up else ""
            if not host:
                self._json({"error": "一个成员都没检测到"}, 400)
                return
            members = [m for m in members if m in up] or [m for m in up if m != host]
            if not members:
                members = [host]
            rid = orchestrate(q, host, members)
            self._json({"run": rid})
            return

        if path == "/api/dialog":
            # 两个成员面对面来回答同一话题，各自看到对方的原话
            a = body.get("a")
            b = body.get("b")
            q = (body.get("text") or "").strip()
            rounds = max(1, min(4, int(body.get("rounds") or 2)))
            if a not in AGENTS or b not in AGENTS or not q:
                self._json({"error": "参数不对"}, 400)
                return
            rid = uuid.uuid4().hex[:8]
            with RUNS_LOCK:
                RUNS[rid] = {"id": rid, "question": q, "host": a,
                             "members": [a, b], "status": "running",
                             "steps": [], "final": "", "reasoning": "双人对谈",
                             "started": time.time(), "updated": time.time(),
                             "error": "", "dir": ""}
            threading.Thread(target=_dialog,
                             args=(rid, q, a, b, rounds), daemon=True).start()
            self._json({"run": rid})
            return

        self._send(404, "not found")


def _dialog(run_id, question, a, b, rounds):
    """A 先说，B 回应，A 再回应……每轮都把对方原话贴进去。"""
    with RUNS_LOCK:
        RUNS[run_id]["steps"] = [
            {"id": f"r{i + 1}", "agent": a if i % 2 == 0 else b,
             "task": "", "depends": [], "status": "wait", "text": "",
             "ms": 0, "error": "", "file": ""}
            for i in range(rounds * 2)
        ]
    last_from, last_text = None, ""
    prev = ""
    for i in range(rounds * 2):
        sid = f"r{i + 1}"
        who = a if i % 2 == 0 else b
        other = b if who == a else a
        prompt = f"话题：{question}\n\n"
        if prev:
            prompt += (f"{AGENTS[other]['label']} 刚才说：\n{prev}\n\n"
                       f"你要接话。同意就补充它没说到的，不同意就直接反驳并给出理由。"
                       f"不要复述它说过的话，不要说客套话。")
        else:
            prompt += "先说你的观点，说具体，说透。"
        _step_update(run_id, sid, status="run")
        r = run_member(who, prompt)
        txt = r.get("reply", "")
        _step_update(run_id, sid, status="done" if txt else "failed",
                     text=txt[:20000], error=r.get("error", "")[:400],
                     ms=r.get("ms", 0))
        if txt:
            prev = txt[:3000]
            last_text = txt
        with RUNS_LOCK:
            if run_id in RUNS:
                RUNS[run_id]["steps"][i]["agent"] = who
    _set(run_id, status="done", final=last_text or "两边都没回应。")


# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(description="一个群聊，所有 AI")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--list", action="store_true", help="列出检测到的成员")
    ap.add_argument("--no-open", action="store_true", help="不自动开浏览器")
    ap.add_argument("--host", help="指定主持人（默认第一个可用的）")
    ap.add_argument("--init-config", action="store_true",
                    help="生成 ~/.agent-hub/agents.json 模板")
    ap.add_argument("--scan", action="store_true",
                    help="扫 PATH 里像 AI CLI 但还没在清单里的程序")
    args = ap.parse_args()

    if args.scan:
        known = {k: resolve(k) for k in AGENTS}
        hits = scan_unknown()
        if not hits:
            print("PATH 里没扫到新的 AI 命令行工具。")
        else:
            print(f"扫到 {len(hits)} 个可能是 AI CLI 的程序：")
            for name, full in hits:
                print(f"  · {name:<22} {full}")
            print("\n想接进群聊：写进 ~/.agent-hub/agents.json，例如")
            print('  {"mytool": {"label":"我的工具","cmd":["%s","{prompt}"],'
                  '"tags":["通用"]}}' % (hits[0][0] if hits else "mytool"))
        print()
        return 0

    if args.init_config:
        os.makedirs(STATE, exist_ok=True)
        sample = {
            "_说明": "加自己的 AI：key 是命令名，cmd 是参数列表，{prompt} 会被替换成问题",
            "mytool": {
                "label": "我的工具", "color": "#66d9ef",
                "cmd": ["mytool", "ask", "--prompt", "{prompt}"],
                "tags": ["通用"], "note": "随便写", "timeout": 600,
            },
        }
        with open(CONF_PATH, "w", encoding="utf-8") as f:
            json.dump(sample, f, ensure_ascii=False, indent=2)
        print(f"已写入 {CONF_PATH}")
        return 0

    if args.list:
        up = available()
        print(f"检测到 {len(up)} 个可用成员：")
        for k in up:
            c = AGENTS[k]
            print(f"  ✅ {k:<14} {c['label']:<14} {'、'.join(c['tags'])}")
        miss = [k for k in AGENTS if k not in up]
        if miss:
            print("\n没装（不在 PATH）：" + ", ".join(miss))
        print(f"\n配置文件：{CONF_PATH}")
        return 0

    up = available()
    if not up:
        print("一个成员都没检测到。先装 codex / claude / opencode 之一。")
        return 1

    host = args.host if args.host in up else up[0]
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Agent Hub 已启动：{url}")
    print(f"可用成员 {len(up)} 个：{', '.join(up)}")
    print(f"主持人：{host}（{AGENTS[host]['label']}）")
    print("Ctrl+C 退出")
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
