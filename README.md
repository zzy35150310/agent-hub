# Agent Hub · 一个群聊，所有 AI

> 你的电脑上可能装着 Codex、Claude Code、OpenCode、Qwen、CodeBuddy。
> 每一个都很强，但它们互不相通 —— 想比较答案得来回切窗口，想让 A 写 B 审得手动复制粘贴。

这个工具把它们拉进**同一个窗口**。

```
群聊模式   你 @ 谁，谁回答。点「所有人」，并行各答一份，答案并排。
主持模式   你只跟一个「主持人」说话。他判断该自己答还是派给手下，
           派出去的任务自动拆解、按依赖排队执行，最后他汇总成一个答复给你。
```

![主持模式](docs/host-run.png)

---

## 真交流，不是让 API 互相调

这是这个项目和「套壳聊天工具」最大的差别，值得单独说。

```
调 API 的做法    把每个 AI 当 HTTP 接口，你来我往发字符串。
                 中间没有工具、没有文件、没有执行结果，
                 AI 之间"交流"的只是一段文字，它说什么就是什么。

这里的做法       每个成员是一个**真进程** —— 自己的工具、自己的上下文、
                 自己的 shell 权限。所有成员共用同一个工作目录：
                    · A 写的文件，B 能直接读、能改、能跑
                    · B 的产出落成文件，C 拿着它继续干
                    · 交接的是磁盘上的东西，不是一句"我已经做完了"
```

实测跑过的一次（三个成员接力做汇率工具）：

```
t1  claude    写 fx.py              149 秒   →  fx.py 躺在目录里
t2  opencode  读 fx.py，写 cli.py   127 秒   →  真的 import 了 t1 的函数
t3  codex     读 cli.py，写 USAGE   123 秒   →  命令和参数跟代码对得上
```

三个进程、三种厂商的 CLI，跑在同一个目录里，靠文件交接，最后主持人汇总。

---

## 为什么调命令行而不是调 API

```
API   = 模型
CLI   = Agent：自带文件读写、代码执行、工具调用
```

Agent 值钱的地方在**能动手**。直接调 API 等于把它退回成 ChatGPT。

---

## 用法

```bash
python3 hub.py                  # 起服务，自动开浏览器
python3 hub.py --port 8790      # 换端口
python3 hub.py --list           # 看检测到了哪些成员
python3 hub.py --scan           # 扫 PATH 里像 AI CLI、但还没接进来的程序
python3 hub.py --host claude    # 指定主持人
python3 hub.py --init-config    # 生成自定义成员的配置模板
```

需要 Python 3.8+，零依赖。

---

## 支持哪些成员

内置 18 个，命令能跑就自动出现在界面上：

| 成员 | 命令 |
|---|---|
| codex | `codex exec -s workspace-write --skip-git-repo-check` |
| claude | `claude -p` |
| opencode | `opencode run` |
| qwen | `qwen -p` |
| codebuddy | `codebuddy -p` |
| gemini | `gemini -p` |
| cursor-agent | `cursor-agent -p` |
| copilot | `copilot -p` |
| aider | `aider --message --yes` |
| crush / goose / amp / droid / iflow / openclaw | 各自的 run 模式 |
| autoglm | `autoglm run --task`，豆包浏览器代理，能真的开网页干活 |
| sgpt / tgpt / llm | 纯问答类 |

**二进制名不同也能认出来**（`cursor` 和 `cursor-agent`、`claude` 和 `claude-code` 这类），别名表在 `ALIASES` 里。

### 加一个不在清单里的 AI

写进 `~/.agent-hub/agents.json`：

```json
{
  "mytool": {
    "label": "我的工具",
    "color": "#66d9ef",
    "cmd": ["mytool", "ask", "--prompt", "{prompt}"],
    "tags": ["通用"],
    "timeout": 600
  }
}
```

`{prompt}` 会被替换成问题文本；没有占位符就把问题追加到参数末尾。

**要求只有一条：它支持「问一句、答一段」的非交互调用。**

---

## 主持模式的界面是**左任务栏 + 右详情**：左边一列编号任务（谁在做、做到哪、多久），
点哪一条右边就换成它的任务描述和产出；汇总单独一项在最下面。

## 主持模式怎么跑的

```
你说话
  ↓
主持人输出 JSON 计划（拆成几个任务、派给谁、谁依赖谁）
  ↓
按依赖建图，无依赖的并行跑，有依赖的等上游落盘
  ↓
每个任务的产出写成 T1.md / T2.md…，同时塞进下游的 prompt
  ↓
主持人读全部产出，汇总成给你的答复
```

计划格式（主持人自己生成，你不用管）：

```json
{
  "reasoning": "一句话说明怎么拆的",
  "tasks": [
    {"id": "t1", "to": "claude",   "task": "...", "depends": []},
    {"id": "t2", "to": "opencode", "task": "...", "depends": ["t1"]}
  ]
}
```

**它是真的会判断要不要拆。** 实测问它「写一个判断回文的函数」，它答：

> 这是一个单文件、几十行的简单函数，自己直接写比派给成员更快，拆开反而增加沟通成本，所以不拆。

然后直接给了代码。这比无脑拆三份有用。

### 容错做了什么

```
字段名不统一     depends / depends_on / deps / after / 依赖 都认
不给 id          自动编号 t1 t2 t3
依赖写了不存在的 id  剔除，不卡死
依赖成环         检测到就强行推进，不无限等待
派给不存在的人    回落到主持人自己
同一成员多个任务  分批跑，不抢同一个工作目录
```

这些都写了断言测试，8 组全部通过。

---

## 每次跑完目录里留下什么

```
~/.agent-hub/runs/<id>/
    plan.raw.txt    主持人原始计划（排查它到底怎么想的）
    T1.md T2.md…    每个任务的任务描述和产出
    board.json      任务看板
    FINAL.md        最终汇总
    <实际产物>        fx.py / cli.py / README.md 这些真东西
```

产物是真的文件，可以直接拿去用。

---

## 安全

```
只监听 127.0.0.1     外网碰不到，不用配防火墙
命令走参数列表        不经过 shell，你说的话永远不会被当成命令执行
每条命令有超时        卡住的进程被杀掉，不拖死整个群聊
工作目录限定          agent 在 ~/.agent-hub/runs/<id>/ 里干活
```

Codex 需要 `-s workspace-write` 才能写文件（默认只读，那样文件交接就断了）。

---

## 已知限制

```
串行         同一个成员一次只跑一个任务
无流式       拿到整段才显示，不是一字一字蹦
无持久会话   每次都是新进程，上下文靠 prompt 里带
成员要登录     CodeBuddy、Qwen 没登录时会把错误如实显示出来
AutoGLM      已接进来但没实测（它会开浏览器窗口，怕打断你干活）
```

---

## 接口

```bash
GET  /api/agents                可用成员、全部成员、配置路径
POST /api/ask                   {agent, text, history}     群聊单问
POST /api/orchestrate           {text, host, members}      主持模式，返回 run id
GET  /api/run?id=<id>           轮询进度
GET  /api/runs                  最近的运行记录
```

MIT License
