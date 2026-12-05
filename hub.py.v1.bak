#!/usr/bin/env python3
"""
Agent Hub · 把不同厂商的 AI 拉进同一个群聊
================================================

问题：豆包、Codex、Claude Code、OpenCode、Qwen X 每一个都很强，但它们互不相通。
     想比较它们对同一个问题的回答？想在同一个对话里让 A 写、B 审？
     现在只能来回切窗口、手动复制粘贴。

这个工具做的事：在你自己的电脑上开一个**群聊**，把这些软件都拉进来。
     你 @ 谁，谁就回答。@所有人，就并行问全部，答案并排出来。

它是怎么接进去的
----------------
    Codex        →  codex exec "问题"
    Claude Code  →  claude -p "问题"
    OpenCode     →  opencode run "问题"
    Qwen Code    →  qwen -p "问题"

全都是「一次性问答」模式：问一句、等它想完、拿回整段回答。
没有侵入、不需要 API key、不需要它们开放接口 —— 只要能跑命令行就行。

为什么不直接调 API
------------------
    API 是「模型」，这些软件是「Agent」。
    Agent 自带工具、文件读写、代码执行 —— 那才是它们值钱的地方。
    直接调 API 等于把 Agent 退回成模型。

用法
----
    python3 hub.py                 # 起服务，浏览器会自动打开
    python3 hub.py --port 8790     # 换端口
    python3 hub.py --list          # 只列出检测到的 agent

安全
----
    只监听 127.0.0.1，外网碰不到。
    命令用参数列表传（不走 shell），问题文本不会被当成命令执行。
    每条命令有超时上限，卡住的进程会被杀掉。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web", "index.html")

# ---------------------------------------------------------------- 适配器
# 每个 agent 就是「一条命令模板」。{prompt} 会被替换成问题文本。
# 想加新的软件，照着加一条就行 —— 只要它支持一次问答。
AGENTS = {
    "codex": {
        "label": "Codex",
        "color": "#5cffbe",
        "cmd": ["codex", "exec", "--skip-git-repo-check", "{prompt}"],
        "timeout": 240,
        "note": "OpenAI Codex CLI",
    },
    "claude": {
        "label": "Claude",
        "color": "#ffb27a",
        "cmd": ["claude", "-p", "{prompt}"],
        "timeout": 240,
        "note": "Claude Code",
    },
    "opencode": {
        "label": "OpenCode",
        "color": "#7ea6ff",
        "cmd": ["opencode", "run", "{prompt}"],
        "timeout": 240,
        "note": "OpenCode（可换任意模型）",
    },
    "qwen": {
        "label": "Qwen",
        "color": "#c58bff",
        "cmd": ["qwen", "-p", "{prompt}"],
        "timeout": 240,
        "note": "Qwen Code",
    },
    "codebuddy": {
        "label": "CodeBuddy",
        "color": "#ffd24a",
        "cmd": ["codebuddy", "-p", "{prompt}"],
        "timeout": 240,
        "note": "腾讯 CodeBuddy（参数可能不同，按需改）",
    },
}

# 子进程环境：把常见的安装路径都带上，避免找不到命令
ENV = dict(os.environ)
ENV["PATH"] = ":".join([
    ENV.get("PATH", ""),
    "/opt/homebrew/bin",
    "/usr/local/bin",
    os.path.expanduser("~/.opencode/bin"),
    os.path.expanduser("~/.local/bin"),
])


def available():
    """检测哪些 agent 的命令真的存在。"""
    names = []
    for key, cfg in AGENTS.items():
        exe = cfg["cmd"][0]
        if shutil.which(exe, path=ENV["PATH"]):
            names.append(key)
    return names


def build_prompt(question, history, limit=6):
    """把最近几条对话拼进去，让 agent 知道上下文。"""
    if not history:
        return question
    lines = []
    for m in history[-limit:]:
        who = m.get("who", "?")
        text = (m.get("text") or "").strip()
        if not text:
            continue
        lines.append(f"[{who}] {text[:400]}")
    if not lines:
        return question
    return ("以下是之前的对话，供你参考上下文：\n" + "\n".join(lines) +
            f"\n\n现在回答这个问题：\n{question}")


def clean_output(raw):
    """去掉终端颜色码和 CLI 的装饰行，只留回答正文。"""
    import re
    txt = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", raw or "")
    txt = re.sub(r"\x1b\][^\x07]*\x07", "", txt)
    keep = []
    for line in txt.splitlines():
        s = line.rstrip()
        # 跳过纯装饰行
        if s.strip() in ("", "> build · deepseek-v4.1-flash-free"):
            continue
        if s.strip().startswith("tokens used"):
            continue
        if re.fullmatch(r"[\d,]+", s.strip()):
            continue
        keep.append(s)
    return "\n".join(keep).strip()


def ask(agent_key, question, history):
    """跑一次问答，返回 {reply, ms, error}。"""
    cfg = AGENTS.get(agent_key)
    if not cfg:
        return {"error": f"未知 agent：{agent_key}"}

    prompt = build_prompt(question, history)
    cmd = [a.replace("{prompt}", prompt) for a in cfg["cmd"]]

    t0 = time.time()
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=cfg["timeout"], env=ENV,
            cwd=os.path.expanduser("~"),
        )
        ms = int((time.time() - t0) * 1000)
        out = clean_output(p.stdout or "")
        err = clean_output(p.stderr or "")
        if not out and err:
            return {"reply": "", "ms": ms, "error": err[:600]}
        return {"reply": out, "ms": ms}
    except subprocess.TimeoutExpired:
        return {"reply": "", "ms": int((time.time() - t0) * 1000),
                "error": f"超时（{cfg['timeout']} 秒）"}
    except FileNotFoundError:
        return {"reply": "", "ms": 0, "error": "命令不存在，可能没装或不在 PATH"}
    except Exception as e:
        return {"reply": "", "ms": 0, "error": str(e)}


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "AgentHub/1.0"

    def log_message(self, fmt, *args):
        # 只记录出错的请求，正常请求不刷屏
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

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            try:
                with open(WEB, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(500, "找不到 web/index.html")
        elif path == "/api/agents":
            self._send(200, json.dumps({
                "available": available(),
                "all": {k: {"label": v["label"], "color": v["color"],
                            "note": v["note"]} for k, v in AGENTS.items()},
            }, ensure_ascii=False))
        else:
            self._send(404, "not found")

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/ask":
            self._send(404, "not found")
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._send(400, json.dumps({"error": "请求格式不对"}))
            return

        agent_key = body.get("agent", "")
        question = (body.get("text") or "").strip()
        history = body.get("history") or []
        if not question:
            self._send(400, json.dumps({"error": "问题不能为空"}))
            return

        result = ask(agent_key, question, history)
        result["agent"] = agent_key
        self._send(200, json.dumps(result, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description="把不同 AI 拉进同一个群聊")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--list", action="store_true", help="只列出检测到的 agent")
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()

    if args.list:
        print("检测到的 agent：")
        for k in available():
            print(f"  ✅ {k:<12} {AGENTS[k]['label']:<12} {AGENTS[k]['note']}")
        missing = [k for k in AGENTS if k not in available()]
        if missing:
            print("\n没装或不在 PATH：")
            for k in missing:
                print(f"  ·  {k}")
        return 0

    up = available()
    if not up:
        print("一个 agent 都没检测到。先确认至少装了 codex / claude / opencode / qwen 之一。")
        return 1

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Agent Hub 已启动：{url}")
    print("可用 agent：" + ", ".join(up))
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
