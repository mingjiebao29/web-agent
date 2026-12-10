# 系统架构

本文描述当前源码的实际结构。安装与日常操作见 [README](../README.md) 和 [使用指南](user-guide.md)，开发约定见 [开发指南](development.md)。

## 整体结构

Web Agent 是分层单体应用：一个 Python 进程提供本地 HTTP 服务、网页资源和后台任务。业务流程通过构造函数注入存储、模型与工具实现，组合入口是 `web_agent/bootstrap.py`。前端使用原生 JavaScript、HTML、CSS，没有前端构建框架或独立微服务。

```mermaid
flowchart TD
    Browser[浏览器：原生 JavaScript / HTML / CSS] --> HTTP[web/server.py 与 routes.py]
    HTTP --> Accounts[Accounts：账号与访客应用范围]
    Accounts --> Tasks[TaskManager：后台任务与取消]
    Tasks --> Chat[ChatService：编排一轮问答]
    Chat --> Skills[SkillRouter / 技能快照]
    Chat --> Memory[个人档案与 Memory]
    Chat --> Inputs[InputPreparation]
    Inputs --> Materials[MaterialsService：全文 / 摘要 / 初始检索]
    Inputs --> Context[Context：预算 / 历史窗口 / 会话压缩]
    Materials --> Documents[DocumentStore / DocumentLibrary]
    Chat --> Policy[SearchWorkflow：搜索开关与网页来源编号]
    Policy --> Loop[AgentLoop：通用工具控制]
    Loop --> Runner[GenerationRunner：单次生成 / 重试 / 诊断]
    Loop --> Executor[ToolExecutor 与 ToolRegistry]
    Executor --> Calculator[Calculator]
    Executor --> Tavily[TavilySearch]
    Executor --> Documents
    Skills --> Runner
    Memory --> Runner
    Materials --> Runner
    Context --> Runner
    Runner --> Adapter[ChatModel / DeepSeekModel]
    Adapter --> DeepSeek[外部 DeepSeek API]
    Tavily --> SearchAPI[外部 Tavily API]
```

图中的依赖描述应用协作关系。外部搜索协议只存在于搜索适配器；模型协议及 SSE 解析只存在于模型适配器。`SearchWorkflow` 是搜索策略封装，不为每个工具创建独立 Workflow。

## 目录与职责

| 位置 | 职责 |
|---|---|
| `domain.py` | 会话、生成选项、工具调用与结果等数据结构，以及存储和模型契约 |
| `bootstrap.py`、`config.py` | 读取配置、选择实现、注入依赖和注册内置工具 |
| `application/chat.py` | 串联技能、记忆、输入准备、生成与提交会话；不直接实现搜索协议 |
| `application/input_preparation.py` | 划分文本与图片、准备材料、绑定本轮文件工具权限、组装输入并合并证据 |
| `application/materials.py` | 材料策略、完整阅读、阅读笔记及初始检索 |
| `application/context.py` | 完整请求的大小检查、近期历史窗口及早期对话摘要 |
| `application/generation.py` | 一次模型生成的重试、能力检查、故障切换与调用诊断 |
| `application/agent_loop.py`、`tools.py` | 多轮工具闭环、预算、Schema 校验、执行、错误和事件 |
| `application/sessions.py`、`tasks.py` | 会话操作、导入导出，以及任务状态、停止和恢复 |
| `infrastructure/` | SQLite、文件存储、模型 API、搜索 API、技能与本地检索的具体实现 |
| `web/` | HTTP 路由、Markdown 安全渲染、静态页面与前端交互 |
| `skills/` | 技能说明和文本参考资料，不是可执行脚本目录 |

## 一次聊天请求

```mermaid
sequenceDiagram
    participant UI as 浏览器
    participant Web as HTTP / Accounts
    participant Task as TaskManager
    participant Chat as ChatService
    participant Input as InputPreparation / Context
    participant Loop as SearchWorkflow / AgentLoop
    participant Gen as GenerationRunner
    participant Tool as ToolExecutor
    UI->>Web: 消息、附件引用、会话选项
    Web->>Task: 在账号与会话范围内启动任务
    Task->>Chat: 获取会话变更锁，建立运行记录
    Chat->>Gen: 按需执行已有技能路由与 Memory 处理
    Chat->>Input: 准备材料、历史及图片
    Input->>Gen: 必要时生成材料笔记或早期历史摘要
    Input-->>Chat: 有预算限制的消息、证据及覆盖记录
    Chat->>Loop: 消息与请求级文件工具绑定
    loop 工具执行预算内
        Loop->>Gen: 不可见的工具规划
        Gen-->>Loop: 结构化 Tool Calls 或 READY
        opt 需要工具
            Loop->>Tool: 校验权限、参数并执行
            Tool-->>Loop: 结果或结构化错误
            Loop-->>UI: 工具开始、完成或失败事件
        end
    end
    Loop->>Gen: 保留工具协议，tool_choice=none
    Gen-->>UI: 最终回答流
    Chat->>Chat: 保存原始问答、证据、工具事件与会话摘要缓存
    Task-->>UI: 完成或可恢复的中断状态
```

服务端读取模型 SSE；浏览器接收本应用的 NDJSON。两者不是同一协议。技能路由、Memory、材料笔记和历史压缩直接调用 GenerationRunner，不通过 AgentLoop 获得工具权限。

普通对话也可能产生短工具规划请求。未配置模型密钥时使用 `LocalPreviewModel`，它不代表真实推理能力。不支持工具的模型保留普通生成路径。

## 材料与 Hybrid RAG

当前材料策略复用已有技能路由返回的 `material_mode`；手动技能模式或缺少该字段时，使用本地意图规则，不增加专门的 LLM 分类请求。

- **具体文件问答**：初始调用 `DocumentStore.search()`，只注入预算内的片段，覆盖标记为 `partial`。无命中不会被标成已通读。
- **全文阅读或整体摘要**：可容纳时注入原文；否则分段产生阅读笔记，必要时压缩并缓存，保留完整阅读路径及处理覆盖记录。
- **自主补查**：`file_search` 使用同一检索入口。已提供片段只返回既有标签；新片段分配后续 `[S…]`，合并到本轮证据并持久化。

检索范围是本轮可信的会话文字文档 ID 集合。Schema 不接受任意文档 ID；工具 handler 按请求绑定，不通过修改共享注册表切换会话范围。没有可用文字文档时，不向模型提供 `file_search`。账号隔离依赖账号自己的存储目录，文件工具再执行会话范围检查。

### 索引与 Embedding

`DocumentLibrary` 导入文字后调用 `chunk_text()`，按标题和段落分块，默认约 900 字符；同标题下可复用不超过 100 字符的上一段。分块保留标题、源文行号和文本，图片不进入文字索引。

SQLite 同时保存文档元数据、分块、float32 向量及 FTS5 全文索引。查询在允许的文档集合中统一计算向量排名与 BM25 排名，再以 RRF 融合；不是逐文档排名后直接比较分数，也没有 ANN 或重排模型。

默认 `HashingEmbedder` 是 2048 维归一化词汇／字符特征，不是神经语义模型。可选 FastEmbed 配置见 [使用指南](user-guide.md#文件检索配置)。E5 适配器明确添加 query／passage 前缀、执行归一化并限制 512 tokens。

索引保存模型标识、FastEmbed 版本、权重／分词器指纹与维度。规格改变后，在单个 SQLite 事务内重算已有分块向量；原文件、分块 ID、行号和 FTS 保留，失败回滚。旧连接写入前复查规格，防止混合不同向量。模型加载失败不会自动换用另一个模型。权重可在账号应用之间共享，但账号文档与索引不共享。

## 工具控制与事件

当前内置工具为 `calculator`、可配置的 `web_search`，以及请求级提供的 `file_search`。

- 全局最多 4 个执行轮次、累计 8 次执行，搜索额外最多 2 次；Tavily 的配置和开关不改变其他工具额度。
- ToolExecutor 默认执行超时 10 秒、最多 4 个工作槽，结果 JSON 最多 16000 字符；Tavily 适配器另有 8 秒网络超时。
- 完整批次先检查工具 ID 和 Call／Result 配对。被预算跳过的调用仍收到配对错误，不发布虚假的已执行搜索失败事件。
- 每次追加结果后重新检查完整上下文；规划结果不作为可见回答。
- 最终生成保留工具定义并明确使用 `tool_choice=none`，不靠隐藏 DSML 文本掩盖协议问题。
- `tool_start`、`tool_complete`、`tool_failed` 复用任务、会话及 NDJSON 事件通道。

Calculator 使用受限 AST，不调用 `eval`／`exec`。取消令牌停止调用方等待并尽可能关闭外部连接；部分底层工作可能到自身超时才退出，不承诺撤销已经发生的外部请求。

## Context Compaction 与 Memory

文本上下文默认预算是 **32000 字符**，不是模型 token 数；图片另有数量及编码大小上限。Context 同时计算工具定义、调用元数据和重放的推理内容，最终检查不允许拆散工具配对。

当待组装历史接近约 80% 预算、且有足够历史轮次时，尝试把早期前缀摘要，保留最近两轮有效完整问答。会话 `compaction` 保存摘要、覆盖边界、版本与历史指纹；后续只摘要新增的旧历史，正常提交会话时一起保存。

编辑、删除或重新生成影响已覆盖的历史时，指纹检查使缓存失效。摘要格式、长度、输入预算或模型请求失败时退回原历史窗口。原始聊天不被摘要替换；导出／导入不把派生摘要当作原始记录。

这与 Memory 是两件事：Memory 是账号级个人档案及跨会话记忆；Compaction 只帮助当前会话在有限上下文里保留早期信息。两者也不替代 RAG 的文档证据。

## 数据、引用与部署边界

```text
data/
├─ accounts.sqlite3
├─ users/<账号ID>/
│  ├─ sessions.sqlite3
│  ├─ memory.sqlite3
│  ├─ documents/          原文件、文字、图片衍生文件与 index.sqlite3
│  ├─ notes/              材料阅读笔记缓存
│  ├─ runs/               模型调用诊断
│  ├─ tasks/              任务检查点
│  └─ skills/             个人技能
└─ 其他运行缓存           不纳入版本控制
```

组合根应用也会建立自身存储；登录应用使用 `users/<账号ID>`，访客应用使用独立系统临时目录。登录令牌保存在进程内，服务重启不等于账号数据丢失。

前端从实际证据集合构造 `[S…]` 的来源面板锚点，从搜索返回集合构造 `[W…]` 的网页链接；Markdown 渲染只为允许集合生成引用，代码块保持原样。该机制帮助核对引用身份，不能证明引用完全支持模型断言。

HTTP 服务使用 Python 标准库并绑定 `127.0.0.1`；聊天、文件与诊断可能包含私人信息。当前是本地应用，不是已经完成公网上线加固的托管服务。

技术取舍是保留原生前端、SQLite、文件存储和可选本地 ONNX Embedding，减少本地运行与部署依赖。没有引入微服务、通用脚本执行沙箱、MCP、连接器或额外推理框架。
