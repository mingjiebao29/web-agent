# Web Agent

Web Agent 是一个在本地运行、通过浏览器使用的通用 AI 智能体应用。它以自研 Agent Harness 连接专业技能、长期记忆、工具调用、文档检索与上下文管理，支持面试练习、科研讨论、文件阅读和日常问答。

项目使用 Python、SQLite 和原生 JavaScript 实现，保留分层单体与依赖注入，不依赖大型智能体框架。现有自动化回归记录为 **234 项全部通过**（201 项 Python、33 项 JavaScript）。

## 核心能力

| 能力 | 可以完成的工作 |
|---|---|
| **Skills** | 自动选择面试教练、科研助手和情感陪伴，也可手动固定；登录后可创建、编辑、启停及导入导出个人技能 |
| **Memory** | 保存明确的用户事实与偏好，支持摘要查看、编辑、清空和跨会话使用 |
| **Tools** | 模型按需调用 Calculator、Web Search 与 File Search，共用参数校验、预算、超时、取消和执行事件 |
| **Hybrid RAG** | 文档分块后融合 BM25 与向量排名；具体问题优先检索，整体阅读保留全文／摘要，自主补查沿用来源编号 |
| **Context Compaction** | 接近字符预算时增量摘要早期对话，保留近期完整问答；缓存可持久化、失效和失败回退，原始聊天不变 |

还支持图片问答、可点击来源、会话导入导出、历史消息编辑，以及回答停止、重试和继续。界面提供简体中文、繁体中文与英文。

## 系统架构

![Web Agent 系统架构](docs/assets/architecture.png)

`ChatService` 编排一轮请求，`InputPreparation` 准备材料、历史与图片，`GenerationRunner` 处理单次生成和重试，`AgentLoop` 管理有限行动循环。模型与搜索协议封装在适配器中，存储和工具实现由 `bootstrap.py` 注入。

工具全局最多执行 **4 轮、累计 8 次**，Web Search 在累计额度内最多 2 次。工具结果反馈给模型后继续决策，最终生成保留工具定义并以 `tool_choice=none` 收尾；中间协议内容不作为可见答案。

![核心任务执行流程](docs/assets/agent-workflow.png)

模块职责、索引一致性、权限范围和状态管理见[系统架构](docs/architecture.md)。

## 安装与启动

准备 Python 3.11 或更新版本。以下为 Windows PowerShell 示例：

```powershell
git clone https://github.com/mingjiebao29/web-agent.git
cd web-agent
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

在 `.env` 填入自己的 DeepSeek Key：

```dotenv
DEEPSEEK_API_KEY=你的DeepSeek密钥
# 可选：联网搜索
TAVILY_API_KEY=
```

然后启动：

```powershell
.\.venv\Scripts\python.exe -m web_agent --port 8788
```

浏览器打开 [http://127.0.0.1:8788](http://127.0.0.1:8788/)。下次直接执行启动命令，修改配置后需要重启。没有 DeepSeek Key 时可以打开本地预览，但不会生成真实模型回答。

Linux／macOS 可使用 `python3 -m venv .venv`，之后将上述 Python 路径换为 `.venv/bin/python`；配置文件同样位于项目根目录。

## 模型与配置

项目内置 DeepSeek Flash（`deepseek-flash`）与 DeepSeek Pro（`deepseek-v4-pro`），新对话默认 Flash，图片输入当前适配 Flash。实际可用性取决于服务与账号权限。

| 环境变量 | 用途 |
|---|---|
| `DEEPSEEK_API_KEY` | 真实聊天所需，使用自己的服务密钥 |
| `TAVILY_API_KEY` | 可选；留空不影响普通聊天、文件检索和计算器 |
| `DEEPSEEK_MODEL` | 默认模型，初始为 `deepseek-flash` |
| `DEEPSEEK_URL` | 模型请求端点 |
| `WEB_AGENT_DATA_DIR` | 本地数据目录，默认为 `data` |
| `WEB_AGENT_PORT` | 默认端口；命令行 `--port` 可覆盖 |
| `WEB_AGENT_SYSTEM_PROMPT` | 基础系统提示 |

完整示例见 [.env.example](.env.example)。环境变量优先于 `.env`。真实模型和搜索服务可能计费；路由、记忆、材料笔记及历史压缩也可能产生模型请求。

### 默认轻量检索与可选语义模型

默认 HashingEmbedder 无需下载权重：

```dotenv
WEB_AGENT_EMBEDDING_BACKEND=hashing
WEB_AGENT_EMBEDDING_MODEL=hash-ngram-v1
```

需要增强语义／跨语言检索时，可安装 `pip install -e ".[neural-retrieval]"` 并配置 FastEmbed，例如 `intfloat/multilingual-e5-large`。模型权重和缓存由本机管理，不包含在源码中。支持选项、资源需求和重建行为见[文件检索配置](docs/user-guide.md#文件检索配置)。

## 自动化测试

最近一次完整回归记录（2026-12-10）：

| 测试集 | 通过 | 失败／错误 | 跳过 |
|---|---:|---:|---:|
| Python | 201 | 0 | 0 |
| JavaScript | 33 | 0 | 0 |
| **合计** | **234** | **0** | **0** |

在已安装依赖的环境中运行现有测试（JavaScript 测试还需 Node.js）：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/test_*.mjs
```

测试使用 Mock、临时存储及本地 HTTP 服务验证协议与状态，不要求真实 API Key。覆盖工具配对与预算、超时取消、记忆缓存、检索权限与索引重建、上下文压缩、任务恢复和前端交互。完整范围与验证边界见[测试说明](docs/evaluation.md)。以上为既有运行结果，本次公开文档整理未重新运行测试。

## 项目目录

```text
web-agent/
├─ web_agent/       领域契约、应用服务、基础设施与网页实现
├─ skills/          三个内置技能及参考资料
├─ tests/           Python 与 JavaScript 自动化测试
├─ docs/            公开指南、架构、测试说明与无私人内容的系统图
├─ .env.example     空密钥配置模板
├─ pyproject.toml   包信息、依赖与启动入口
└─ LICENSE
```

- [使用指南](docs/user-guide.md)：文件、技能、记忆、工具和会话操作。
- [系统架构](docs/architecture.md)：请求流程、模块与数据边界。
- [开发指南](docs/development.md)：源码组织、扩展方式和贡献约定。
- [测试说明](docs/evaluation.md)：已有验证结果及适用范围。

## 数据与使用边界

- 应用面向本机使用，默认只监听 `127.0.0.1`，不是已完成公网加固的托管服务。
- 文件支持 PDF、Markdown、TXT；图片支持 PNG、JPEG、WebP。扫描 PDF 不自动 OCR，尚无音频／视频输入及 PDF 图表联合理解。
- Hashing 偏向词汇匹配，语义检索可选。引用帮助核对来源身份，仍需判断证据是否支持具体结论。
- 长材料摘要和早期历史压缩可能丢失细节，失败时按已有策略降级。
- 账号、对话和附件保存在本机；必要问题、历史、材料或图片会发送给模型服务，搜索查询会发送给 Tavily，本地存储不等于完全离线推理。
- `.env`、用户数据库、附件、日志、诊断、模型缓存和本地验证材料不应加入公开提交。

## 许可证

项目采用 [Unlicense](LICENSE)。第三方依赖、字体、KaTeX 和可选模型遵循各自许可证；字体和前端资源附有对应授权文件。
