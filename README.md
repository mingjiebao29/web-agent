# Web Agent

Web Agent 是一个在本地运行、通过浏览器使用的通用 AI 智能体应用。你可以用它提问、阅读文件、查询资料，也可以练习面试、讨论研究或梳理想法。聊天和附件保存在本机，模型回答由 DeepSeek 服务生成。

它围绕五项核心能力组织这些工作：

- **Skills（技能）**：按任务选择面试教练、科研助手等交流方式，也可以手动固定技能。
- **Memory（记忆）**：登录并启用后，保存个人信息和偏好，供后续对话使用。
- **Tools（工具）**：由模型按需调用计算器、网页搜索和文件检索；网页搜索需要额外配置 Tavily。
- **RAG（检索增强生成）**：先从当前会话的文件中查找相关片段，再结合证据回答；整体阅读任务仍可使用全文或摘要。
- **Context Compaction（上下文压缩）**：长对话接近上下文预算时，尝试摘要早期内容，保留近期完整问答，不改写原始聊天记录。

## 可以怎么用

- **问文件中的具体问题**：例如“这份文件的预算是多少？”回答可附来源片段，点击 `[S1]` 等标记查看位置。
- **阅读和整理资料**：要求对整份文件生成摘要时，会使用全文；太长的材料会先整理阅读笔记。
- **查询网络资料**：配置 Tavily 后，模型可搜索网页，并用 `[W1]` 等标记连到返回的来源。
- **计算与练习**：模型可使用内置计算器；面试教练、科研助手和情感陪伴技能提供不同的交流方式。
- **保留进度**：本地账号可保存对话、附件及启用后的个人记忆；回答可停止、重试、继续，也可编辑先前问题。

界面支持繁体中文、简体中文与英文。工具由模型按需选择，不保证每次都会调用。

## 安装与启动

准备 Python 3.11 或更新版本，在项目根目录打开 PowerShell：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

用文本编辑器打开 `.env`，填入自己的密钥：

```dotenv
DEEPSEEK_API_KEY=你的DeepSeek密钥
```

然后启动：

```powershell
.\.venv\Scripts\python.exe -m web_agent --port 8788
```

在浏览器打开 [http://127.0.0.1:8788](http://127.0.0.1:8788/)，使用时保持终端运行。下次使用只需执行启动命令。修改 `.env` 后要重新启动服务。

没有 DeepSeek 密钥时可以打开本地预览，但不会获得真实模型回答。详细操作、备份与常见问题见 [使用指南](docs/user-guide.md)。

## 模型与配置

项目内置 **DeepSeek Flash**（`deepseek-flash`）与 **DeepSeek Pro**（`deepseek-v4-pro`），新对话默认使用 Flash。图片输入目前适配 Flash。实际可用性取决于模型服务与账号权限；这不是任意模型供应商的通用接入接口。

| 配置 | 用途 |
|---|---|
| `DEEPSEEK_API_KEY` | 真实聊天必需；在 [DeepSeek 平台](https://platform.deepseek.com/)获取 |
| `TAVILY_API_KEY` | 可选，只用于网页搜索；留空不影响普通聊天、文件检索与计算 |
| `DEEPSEEK_MODEL` | 默认模型，初始值为 `deepseek-flash` |
| `WEB_AGENT_DATA_DIR` | 本地数据位置，默认为项目内的 `data` |
| `WEB_AGENT_PORT` | 默认端口为 8788；启动时的 `--port` 可覆盖它 |

完整配置示例在 [.env.example](.env.example)。操作系统环境变量优先于 `.env`。模型和搜索服务可能计费，费用以供应商账单为准；自动路由、材料摘要及历史压缩也可能产生模型请求。

### 文件检索模型

默认使用轻量的 **HashingEmbedder**，不需额外密钥或下载权重：

```dotenv
WEB_AGENT_EMBEDDING_BACKEND=hashing
WEB_AGENT_EMBEDDING_MODEL=hash-ngram-v1
```

如需较好的语义或跨语言检索，可选用 FastEmbed。安装方式、模型选项和资源需求见 [使用指南的检索配置](docs/user-guide.md#文件检索配置)。神经模型是可选增强，不是启动必需条件。

## 目录简介

```text
web-agent/
├─ web_agent/       Python 包：应用流程、存储与模型适配、网页界面
├─ skills/          三个内置技能及参考资料
├─ tests/           Python 与 Node 测试程序
├─ docs/            使用、架构与开发记录
├─ data/            本地运行数据及验证记录，不随源码交付
├─ .env.example     配置示例；自己的密钥放在 .env
└─ pyproject.toml   安装信息与依赖
```

- [使用指南](docs/user-guide.md)：操作步骤、设置、备份与问题排查。
- [系统架构](docs/architecture.md)：核心模块、请求流程与技术选型。
- [开发记录](docs/development.md)：各阶段修改与当时的验证情况。

## 已知限制

- 面向本机使用，服务只监听 `127.0.0.1`；未提供面向公网部署的完整运维与安全配置。
- 文件支持 PDF、Markdown、TXT；图片支持 PNG、JPEG、WebP。扫描 PDF 不会自动 OCR，也未提供音频／视频理解。
- 默认 Hashing 检索偏向字词匹配，跨语言能力有限。来源标记能帮助核对出处，不能保证每句回答都正确或有充分依据。
- 长材料笔记与早期对话摘要可能丢失细节；模型或工具失败时会降级，不能保证完成所有任务。
- 问题、必要历史、文件片段和图片可能送往 DeepSeek；网页搜索查询会送往 Tavily。数据保存在本机，并不代表聊天推理完全离线。

## 许可证

项目采用 [Unlicense](LICENSE)。第三方依赖、字体、KaTeX 与可选模型的许可证由各自作者提供，使用或再分发时需另行遵守。
