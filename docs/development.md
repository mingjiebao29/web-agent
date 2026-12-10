# 开发记录

本文保留各阶段开发历史，旧章节中的“当前”、配置、预算、测试数量及供应商价格均指当时状态，不应当作最新说明。当前使用方法见 [README](../README.md) 与 [使用指南](user-guide.md)，最终结构见 [系统架构](architecture.md)。

## 当前交付状态（2026-12-10 整理）

本次只整理文件与文档，未运行测试、未启动模型、未调用真实 API，也没有提交或推送 Git。下面的验证描述来自此前开发记录及本地报告，不是本次重新验收的结果。

| 阶段 | 已落地内容 | 现有验证与边界 |
|---|---|---|
| Phase 0：Architecture Refinement | DocumentStore 契约、共用 atomic_write、InputPreparation 与完整上下文预算 | 保留原有分层单体、依赖注入及业务语义；旧章节保留当时回归记录 |
| Phase 1.5：Tool Calling Foundation | 工具契约、Registry、Executor、AgentLoop 与适配器协议 | Mock 覆盖调用、错误、超时与取消；该阶段没有生产搜索工具 |
| Phase 1.6：Web Search 与 UI | Tavily Basic、自动／手动／停用策略、NDJSON 状态与 W 引用 | 后续真实 Flash＋Tavily 记录保存在本地；不能沿用旧章节“尚无 Key”的描述判断当前能力 |
| 工具扩展：Calculator | 安全 AST 计算器，全局最多 4 轮／8 次执行，搜索另限 2 次 | 已有工具预算、纯计算、混合调用与无 Tavily 场景的测试和真实记录 |
| Phase 2.1：Retrieval Foundation | 默认 Hashing；可选 FastEmbed E5-large；模型配置与事务式索引重建 | E5-large 在 4 份短文件、6 个中英文／跨语种查询中 Top-1 命中 6/6；不是通用质量基准。MiniLM 只核对支持清单，未实测 |
| Phase 2.2：File Search Tool | 注册请求级 file_search，限定账号与会话挂载文件，S 引用与证据持久化 | 现有测试覆盖权限、并发范围、取消、配额及重载；真实 Flash 记录验证文件查询、行号与引用 |
| Phase 2.3：Hybrid RAG | 具体问题初始检索、全文／摘要分流、Agent 补查去重与可点击 S 引用 | 真实记录覆盖具体问答、整份摘要及补查；浏览器记录确认来源面板展开、定位与聚焦 |
| Phase 3：Context Compaction | 近 80% 字符预算压缩早期前缀，保留最近两轮完整问答；增量快照与指纹失效 | 5 项核心 Mock 场景覆盖触发、增量、持久化、历史修改／删除失效及失败回退；该阶段未进行真实模型验证 |
| 命名与路径整理 | 根目录手动改为 web-agent；包名 web_agent；重新生成虚拟环境入口与 editable install | 之前已从上级目录验证基本 HTTP 启动；保留 .env、用户数据及外部模型缓存。此检查未在本次重复执行 |

### 后续搜索协议修正

真实失败记录显示：规划阶段能返回结构化 tool_calls，但最初的最终生成请求去掉了工具定义，模型将工具意图写成 DSML 文本。修正后，最终生成保留工具定义并使用 `tool_choice=none`；工具预算耗尽后根据已有证据正常收尾，不用正则隐藏协议内容。查询在规划阶段改写，未执行的超额请求保持 Call／Result 配对，不发布伪搜索失败事件；前端移除了重复状态和原始摘要展示。

目前通用规划不含搜索专用提示；搜索策略仍位于 SearchWorkflow。默认工具目录已不是空的，全局额度也不再随 Tavily 是否配置而变化。文件检索新增的请求级 handler 不修改共享 Registry 的会话状态。

### 本地验证记录与文件整理

源码仅保留有效测试程序，不附运行结果、密钥、账号数据或模型权重。已有真实调用／浏览器报告保存在本机 `data`，不要把其中私人内容作为公共交付材料。

```text
data/
├─ ui-smoke/                         本机当前配置的运行数据，未归档
└─ delivery-archive/
   ├─ verification/
   │  ├─ real-search-protocol-e10e239d/      真实搜索协议记录
   │  ├─ calculator-verification/           搜索、计算及混合调用记录
   │  ├─ e5-verification-0a0011c2/           E5 小样本检索记录
   │  ├─ file-search-verification-7369d02c/  文件工具记录
   │  └─ hybrid-rag-verification-2d12b3c9/   RAG 与引用定位记录
   ├─ screenshots/                   旧开发与验收截图
   ├─ validation/                    原 docs 内的验证 JSON
   ├─ plans/                         旧多模态规划稿
   └─ documentation/                 整理前 README 的本地副本
```

历史功能验证目录于 2026-12-10 移入 `data/delivery-archive/verification/`。静态检查未发现运行代码或有效测试依赖这些目录；移动前后校验了 52 个文件的 SHA-256，内容不变。旧报告内部保留当时路径，当前位置可对照本地 `data/delivery-archive/verification-move-manifest-2026-12-10.json`，不改写原始实验记录。

本机 `.env` 将 `data/ui-smoke` 配为运行数据目录，且服务正在使用，因此它不属于可安全归档的历史目录；保持原位，不修改配置或用户数据。此归档操作未执行测试，也未提交或推送 Git。

本地报告路径是保留记录的位置，不保证其他电脑存在。`compaction-validation.json` 的早期记录对应材料笔记压缩，不能误认为 Phase 3 对话压缩的真实模型验证。旧草案中的未实现计划不属于已交付功能。

本次移走旧截图、验证导出与规划稿，保留用户数据、.env、虚拟环境、模型缓存及全部有效测试。递归删除字节码缓存的命令被工具自动审核拦截（仅返回 blocked by policy）；因此保留缓存，依靠忽略与导出规则排除，不将其描述为已经删除。

### 源码交付方式

`.gitignore` 排除本地生成物，`.gitattributes` 的 export-ignore 控制 Git 源码归档。新增／修改源码仍需由维护者检查并另行提交；`git archive HEAD` 只包含已提交版本，不会自动包含工作区修改。

维护者完成提交后，可运行：

```powershell
git archive --format=zip --output=../web-agent-source.zip HEAD
```

不要直接压缩整个工作目录；`.venv`、`.env`、运行时数据、模型缓存及测试产物不属于源代码交付。此整理任务未提交代码，也未生成交付压缩包。

## 早期开发记录

以下保留原有章节及其阶段性验证结论，和上面的当前状态区分阅读。

本文面向需要修改代码或排查问题的开发者。使用方法见项目根目录的 README。

## Phase 1.6：Web Search 与 Tool Calling UI

搜索API调研（2026-12-08，均依据官方页面）：

| 服务 | 可用性与配置 | 费用 | 本阶段取舍 |
|---|---|---|---|
| [Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/search) | Bearer Key，HTTPS REST，直接返回title/url/content；需本机网络可访问境外端点 | [每月1000免费credits，Basic每次1credit，按量US$0.008/credit](https://docs.tavily.com/documentation/api-credits) | 选用Basic；不需要SDK，返回结构与当前工具契约接近 |
| [Brave](https://brave.com/search/api/) | 独立索引，需要平台账号与订阅令牌 | 官方当前采用预付credits，标明每月最高US$20免费调用额度；实际单价以账号所选产品为准 | 可作为后续替换方案，本次不增加第二适配器 |
| [博查](https://docs.bocha.cn/api-reference/web-search) | 中国服务平台，Bearer Key，返回网页片段 | [Web Search目录价人民币0.036元/次，另有资源包与充值速率限制](https://docs.bocha.cn/pricing) | 国内网络需求时值得考虑；本次保持单一提供商 |

以上价格与额度可能变化，部署前以官方页面和账号账单为准。本次没有可用TAVILY_API_KEY，
未验证当前网络到Tavily的可达性，也未调用付费模型。不能将Mock通过解释为真实搜索质量验证。

在项目.env或环境变量中添加 `TAVILY_API_KEY=自己的密钥` 后重启。空值不注册web_search，
普通聊天继续工作。密钥以repr=False字段加载，不进入工具定义、事件、请求诊断或前端。
客户端请求固定为Basic，关闭auto_parameters、include_answer、include_raw_content及图片；
本阶段没有Web Fetch、学术搜索或其他工具。

```text
bootstrap -> TavilySearch -> register_web_search(ToolRegistry)
ChatService -> SearchWorkflow -> AgentLoop -> GenerationRunner -> Model Adapter
                   |               |
                   |               +-> ToolExecutor -> TavilySearch
                   +-> citation ID assignment
tool events -> Tasks checkpoint / saved turn -> NDJSON -> search-ui.js
answer + actual source IDs -> Markdown citation allowlist -> clickable sources
```

搜索细节集中在application/web_search.py和infrastructure/web_search.py。ChatService只保存通用
tool_events，Context、Skills、Memory和模型适配器不知道Tavily。现有账号工厂通过Settings
自然继承配置，每个账号仍有独立会话与任务数据。

GenerationOptions新增search_mode，兼容旧会话缺省auto；PATCH会话可单独保存该选项。
auto由模型决定是否调用工具；on在回答前执行一次搜索（查询为本轮问题前400字符），随后允许
必要补查；off不向模型提供web_search。配置缺失、不支持工具或搜索预算不足时显示失败/降级
提示并保留普通聊天。API错误作为已有结构化工具错误处理。注册只接受query及max_results，
不接受用户指定URL或任意端点。

为解决Phase1.5工具输出缓冲导致最终回答不流式的问题，AgentLoop仅增加可选的规划后串流
路径、初始调用和结果处理接缝；普通工具路径保持原样。搜索规划最多512输出tokens、关闭
思考，中间内容不发送到回答；准备完成后通过原GenerationRunner逐片生成答案。自动模式
即便决定不搜索也会增加一次短决策请求，因此存在额外延迟与模型用量。搜索每轮最多1次，
每个回答最多2轮，返回最多5条；Basic服务请求不自动重试，模型可能在额度内补查。

Tavily适配器独立设置8秒I/O超时、1MiB响应上限，限制标题240字符、摘要1000字符、URL1500字符，
去重并拒绝非HTTP(S)、含凭据及不安全字符的URL。沿用10秒ToolExecutor超时与取消令牌。
取消立即停止调用方等待并尝试中断socket；Windows上正在阻塞的底层读取仍可能等到I/O超时
才退出，相关工作线程继续占槽直到退出，不声称可以撤销已发出的外部请求。

结果始终放在tool消息中并标记untrusted，系统说明要求忽略外部命令，不将snippet当作全文。
每轮分配W1、W2等来源ID，同URL复用ID。前端只用textContent展示标题、摘要与查询，不展示
原始JSON。回答中的[Wn]仅能解析到实际返回结果；未知ID被移除，搜索回答中不在来源列表内
的链接降为文本。代码块保持原样。该机制验证引用身份，不保证模型每个事实都被摘要支持，
也不构成对模型提示注入的绝对防护。

tool_start/tool_complete/tool_failed通过既有NDJSON传递，并加入任务checkpoint和回答的可选
tool_events字段。已登录会话重载及导入导出保留查询、状态与来源；访客重载仍按既有语意打开
新临时空间。停止后的未完成记录显示中止，不伪装搜索成功。新增文案支持简体、繁体和英文。

Mock 验收截图为本地测试产物，不纳入 Git 或源码交付。
内置浏览器因kernel assets缺失未启动，改用独立profile的本机无头Chrome验证真实DOM：
正在搜索、模式切换、折叠/展开、有效引用、登录后重载、英文/繁体切换及停用后的普通聊天均通过，
无浏览器JS异常或窄屏水平溢出。截图中的来源是固定Mock数据，不是真实外部搜索。

测试命令：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
node --test tests/test_i18n.mjs tests/test_model_selection.mjs tests/test_scroll.mjs tests/test_search_ui.mjs
```

最终结果：166项Python测试、20项Node测试全部通过；新增17项搜索后端/HTTP/引用测试与5项
前端搜索测试。原有临时目录ResourceWarning与无效PDF测试提示仍可观察到，未导致失败。
git diff --check通过。Mock验证服务已关闭，原有8788服务未停止或替换；使用新代码需手动重启。

## Phase 1.5：Tool Calling Foundation

后端工具闭环已接入最终回答路径，默认工具目录为空，没有注册生产工具。前端、HTTP API、
会话导出和生成选项格式不变。Skills 路由、Memory 提取、材料笔记继续直接调用
GenerationRunner，不获得工具权限。没有加入 Web Search、RAG、历史压缩、MCP、用户工具
管理或 Skill 脚本执行。

```text
bootstrap -> ToolRegistry -> ToolExecutor -> AgentLoop
ChatService -> AgentLoop -> GenerationRunner -> ChatModel -> DeepSeekModel
                 |                               |
                 +-> ToolExecutor                +-> provider serialization / SSE parsing
                 +-> Context budget/pair checks
```

`domain.py` 增加 ToolDefinition、ToolCall、ToolResult；Completion 追加默认空元组
tool_calls，原有位置参数保持兼容。支持工具的模型声明 supports_tools 并接受关键字参数
tools；未声明能力的旧模型继续使用原来的 stream 调用签名。

工具仅在受信任的后端代码初始化时注册：创建 ToolRegistry，调用
`register(ToolDefinition(name, description, parameters), handler)`，再通过
`create_application(settings, tool_registry=registry)` 注入。handler 签名为
`handler(arguments: dict, token: CancellationToken)`，返回可 JSON 序列化的值。
应在处理请求前完成注册；没有运行时工具注册 API。账号应用工厂目前仍按原有流程创建
各自的空目录；此注入入口用于独立应用和测试，不自动向所有账号分发工具。

轻量 schema 是明确受限的 JSON Schema 子集：object、array、string、integer、number、
boolean、null，支持 properties、required、additionalProperties（默认false）、items、
enum、minimum/maximum、minLength/maxLength、minItems/maxItems、description。
拒绝未实现的关键字，schema 最深12层，根参数必须是object；bool不会作为整数接受。
不支持 $ref、组合schema或完整JSON Schema规范。参数最多16000字符，禁止NaN/Infinity。
错误结果统一包含 ok/value/error；未知工具、参数不合法、执行失败、超时、容量耗尽和结果
过大均返回结构化错误，不将任意异常信息泄漏给模型。整轮取消则抛出既有 TaskCancelled。

AgentLoop 默认最多4批工具调用，每批最多8个调用，批内按序执行；随后允许一次最终生成，
若仍请求工具则以既有 modelFailed 错误及内部 reason=toolRoundLimit 终止。模型重试只重试
模型请求，不重新执行此前已完成的工具。工具会话的模型切换仅选择支持工具的适配器。
每个执行器默认工具超时10秒，最多4个活动工作线程，结果值上限16000字符。
模型请求继续使用原有模型超时和有限重试，没有新增整轮墙钟超时配置。

工具调用与结果使用私有临时transcript：检查call ID唯一性，完整配对后才发送下一次模型
请求。每追加一个结果检查完整累计预算，发送前再次检查配对及预算；预算包含工具定义、
调用参数、结果、ID和回传推理。超限时拒绝继续，不裁剪工具结果或留下供模型消费的孤立
消息。已有历史按原有规则选择，工具模式额外恢复保留轮次的推理；续写片段不被当作历史
回答。没有实现 Context Compaction。

DeepSeek适配器负责function协议转换、按index重组流式tool_calls和reasoning_content回传；
工具执行不进入适配器。实现核对依据：
[Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/) 与
[Thinking Mode](https://api-docs.deepseek.com/guides/thinking_mode/)。没有请求付费模型。

工具启用时模型输出先缓冲，中间工具规划不作为最终答案发送；结束后通过既有reasoning和
delta事件发送最终结果。空目录或不支持工具的模型保留原来的逐片流式显示。运行日志仅追加
可选tools/tool_calls/tool_executions诊断字段，原有字段、会话和附件格式不变。

已知限制：Python线程不能被安全强制终止，超时或取消会停止等待、取消子令牌并丢弃迟到结果；
不配合取消的工具仍占用执行槽直到退出，故只允许受信任且主动检查token/设置I/O超时的工具。
没有副作用事务回滚或跨重启exactly-once保证；Tasks的继续/重试会重新启动本轮流程，
不恢复工具transcript。工具细节保存在诊断，不作为跨会话工具历史重播。
上下文仍为字符预算加独立图片限制，不是提供商精确token计量。

验证：149项Python回归测试（原117项加32项工具测试）和15项Node测试全部通过。
新增测试包括普通聊天、单次/批次/多轮调用、参数与schema校验、未知工具、失败、超时、
取消、Tasks停止、上限、工具配对、预算溢出、重试不重复执行、能力降级/切换、推理回传、
SSE分片重组，以及API和会话格式相容性；全部使用Mock或本地测试服务。

## Phase 0：Architecture Refinement（2026-12-08）

保留分层单体、依赖注入、HTTP API 和持久化格式。`bootstrap.py` 显式注入
`InputPreparation`；`ChatService` 继续负责会话版本、技能与记忆调用顺序、生成及提交，
输入准备负责来源分类、材料预算、图片内容和原文回退证据。没有新增工具执行、网络搜索、
RAG 策略或历史压缩。

依赖变化：

```text
之前：ChatService -> MaterialsService / context / MediaStore(documents.root)
      Documents -> Media -> Documents.atomic_write
      Notes -> Documents.atomic_write

之后：ChatService -> InputPreparation -> MaterialsService / context / DocumentStore
      DocumentLibrary.image_content -> MediaStore
      Documents / Media / Notes -> file_io.atomic_write
```

`DocumentStore.image_content(id)` 返回现有图文协议的图片内容块，调用者不接触文件路径；
实际适配器保持原有图片校验、2048px 最大边长、附件读取和导出格式。
`atomic_write` 保持同目录临时文件加原子替换，并在失败时清理临时文件。

最终 `build_messages` 在选择近期完整问答前，为材料、图片名称及续写文本预留空间，
组装后再次检查；完成检查后不再追加内容。续写仍使用原先最后12000字符，完整部分回答
的保存和拼接语意不变。文字继续使用原来的字符预算，不声称精确计算模型 tokens。
图片独立限制为最多8张、URL总长度不超过32 MiB字符（ASCII数据URL）；图片base64不计入
文字预算。超限使用已有 `contextTooLong` 错误，不静默丢弃材料或图片。

验证：改动前104项Python测试通过；改动后117项Python测试及15项Node测试通过。
新增13项覆盖无路径文件替身的混合问答、续写及材料预算、图片数量与载荷、取消、
原文回退、图片读取契约、原子写入失败，以及相对导入图无环／应用层不导入适配器。
测试使用替身和本地HTTP服务，没有调用付费模型。原有访客临时目录ResourceWarning及
无效PDF测试的解析提示仍存在，基线中也可观察到。

保留的边界债务：Tasks与Chat的对象双向引用、Accounts内的账号级应用创建、部分调用方
对runner.catalog的访问，以及Chat中的记忆流程。本阶段不改变其业务语意；模型工具契约
待后续功能实际需要时扩充。

## 代码结构

项目分为数据模型、应用服务、具体实现和 Web 界面四部分，由 `bootstrap.py` 组装。

| 位置 | 职责 |
|---|---|
| `domain.py` | 定义会话、生成参数、模型结果和依赖接口 |
| `config.py` | 读取环境变量与本项目的 `.env` |
| `bootstrap.py` | 选择并组装模型、文件库、存储和应用服务 |
| `application/chat.py` | 协调一轮问答，保存回答、推理和执行记录 |
| `application/context.py` | 组装近期问答和材料内容，控制请求长度 |
| `application/models.py` | 根据用户选择获取模型 |
| `application/materials.py` | 读取全文、生成分段笔记、汇总和复用缓存 |
| `application/generation.py` | 重试、模型切换、逐次请求记录及用量合计 |
| `application/sessions.py` | 管理会话和携带附件的导入导出 |
| `infrastructure/models.py` | 解析 DeepSeek 返回的回答与推理内容 |
| `infrastructure/documents.py` | 解析文件、访问全文、检索原文证据 |
| `infrastructure/notes.py` | 保存和读取材料阅读笔记 |
| `infrastructure/sessions.py` | 使用 SQLite 保存会话 |
| `infrastructure/runs.py` | 保存调用日志，查询近期记录 |
| `infrastructure/retrieval/` | 文件分块、编码、向量与全文检索 |
| `web/server.py`、`routes.py` | HTTP 服务和接口入口 |
| `web/events.py`、`markdown.py` | 流式事件、Markdown 清理与显示 |
| `web/static/` | 聊天页面、诊断页面、样式和三种语言的界面文案 |
| `web/static/js/` | 页面组装、请求传输、对话显示、菜单、设置、搜索和诊断 |

应用服务依赖 `domain.py` 中的接口，具体实现由 `bootstrap.py` 注入。后续面试练习流程和评分功能从应用层扩展。

## 配置

环境变量优先于 `.env`。密钥不写入请求日志。

| 配置项 | 用途 |
|---|---|
| `DEEPSEEK_API_KEY` | DeepSeek API 密钥 |
| `DEEPSEEK_MODEL` | 默认模型，初始值为 `deepseek-flash` |
| `DEEPSEEK_URL` | 模型接口地址 |
| `WEB_AGENT_DATA_DIR` | 数据目录，相对路径以项目根目录解析 |
| `WEB_AGENT_PORT` | 本地服务端口，默认 8788 |
| `WEB_AGENT_SYSTEM_PROMPT` | 通用助手的基本交流要求 |

## 文件与上下文

短材料直接作为完整原文加入请求；长材料逐段生成阅读笔记，再汇总到可容纳的长度。笔记按文件标识、内容校验值、模型和提示版本区分。界面区分原文与阅读笔记，并提供原文查看入口。

默认上下文上限为 32000 字符。系统保留能容纳的完整近期问答对，完整聊天历史仍保存在数据库中。模型返回的推理内容单独保存，历史请求使用用户消息与最终回答。

## 模型调用与错误恢复

模型思考默认打开，读取 `reasoning_content` 字段。回答正文与推理内容分别传输和显示。

连接中断、限流及可重试的服务错误，每个模型最多请求两次；Pro 临时失败时可继续使用 Flash。达到输出长度上限时，扩展预算后重新生成一次。重试会清空界面上未完成的内容，每次尝试仍保留在调用记录中。

有附件时，模型请求最终失败会转为原文证据展示。材料读取未完成时，覆盖记录不会标记为完整。默认输出预算为 8192 tokens，最大 32768；具体参数行为参见 [DeepSeek 官方文档](https://api-docs.deepseek.com/guides/thinking_mode/)。

## 数据位置与诊断

```text
<WEB_AGENT_DATA_DIR>/
  sessions.sqlite3             会话、模型选择、回答与推理
  documents/index.sqlite3      文件来源与检索索引
  documents/doc_*.original     原始附件
  documents/doc_*.txt          提取后的全文
  notes/*.json                 阅读笔记
  runs/*.json                  请求、推理、回答、用量、耗时和恢复记录
  server.log                   HTTP 执行错误
```

同一会话在服务内按顺序执行，使用 SQLite 事务保存。每次文件检索使用独立连接。当前默认运行单个本地服务进程。

诊断页提供近期 100 条记录，可按会话筛选，并查看每次模型请求。正常分段阅读不计入重试统计。导入会话保留原调用编号 `imported_run_id`，原始日志仍位于原数据目录。

## 测试

在项目根目录执行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/test_i18n.mjs
```

前端测试需要 Node.js。自动化测试使用临时目录和模型替身，不调用外部付费接口。

目前有 64 项 Python 测试和 8 项 Node 测试，覆盖模型选择、全文覆盖、笔记缓存、推理保存、重试、降级、诊断、多语言及会话管理。真实 Pro 调用和长材料验证结果见 `verification.json`。

## 可选检索依赖

默认的本地检索使用哈希词语／字符特征与 SQLite FTS5。可选 FastEmbed 编码器通过以下命令安装：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[neural-retrieval]"
```

在 `create_application(..., embedder=...)` 中注入编码器，并使用独立索引目录。

## 专项技能

项目根目录 `skills/` 下按 Agent Skills 方式组织技能包。`infrastructure/skills.py` 扫描入口中的名称与简介，校验技能 ID，并加载入口及相关参考文件。`application/skill_routing.py` 使用模型根据技能简介、参考资源标题、近期四轮对话和附件文件名／格式选择技能及参考文件，不向选择器提供附件全文。原关键词匹配已移除。

`GET /api/skills` 返回技能目录；`PATCH /api/sessions/{id}` 携带 `{"skill_id":"interview-coach"}` 保存选择，空字符串固定通用聊天；`{"skill_mode":"auto"}` 恢复自动选择。新会话默认为 `auto`，手动选择设为 `manual`。旧会话有技能 ID 时保持手动固定，否则使用自动模式。切换从下一轮生效，历史回答保留，导入导出保留选择。

聊天流程将当前技能注入系统上下文，材料与历史仍由原有流程处理。每轮记录的 `skill` 包含技能 ID、内容版本和已加载文件校验值，诊断页可查看。技能参考资料纳入上下文字符预算。当前加载机制使用项目源码目录中的 `skills/`。

加号菜单直接打开文件选择器，技能选择后显示可关闭的标签；粘贴文字附件面板已移除。附件可在任何轮次添加。上传接口暂存到 `pending_document_ids`，消息请求携带本轮文件 ID；成功保存问答时转入已发送的 `document_ids`，失败时保留草稿。每轮单独保存本轮文件 ID，前端在消息上方显示对应卡片。草稿支持移除、刷新恢复和导入导出，移除不影响已发送文件。

## 多模态现状（2026-11-22 核对）

本项目当前接入文字问答及 PDF、Markdown、TXT 的文本提取。扫描 PDF 需要 OCR；图片、音频和视频尚未进入模型输入链路。文件卡片展示和文件理解分别由前端与后端处理。

DeepSeek 官方模型表列出 `deepseek-flash` 支持视觉输入，`deepseek-v4-pro` 不支持。Flash 图文输入使用消息 `content` 数组，其中包含 `text` 和 `image_url` 内容块；支持 JPEG、PNG、GIF、WebP。因此现有提供商可以用于后续图片理解，无须先更换提供商。

图片接入需要增加图片校验与存储、缩略图显示、图文消息组装与历史恢复、图像预算，以及按模型能力检查请求。当前上下文模块按字符串计算预算，不能直接把图文数组替换进去。含图片时应明确选择支持视觉的模型，不向 Pro 发送图片。

官方还提供独立 ASR（语音转文字）与 TTS（文字转语音）接口，本项目尚未调用。语音功能需另接录音／音频上传、转写与播放；视频需另设计抽帧和音轨处理。

核对依据：[模型能力表](https://api-docs.deepseek.com/quick_start/pricing/)、[视觉输入指南](https://api-docs.deepseek.com/guides/vision/)、[应用 API 发布说明](https://api-docs.deepseek.com/updates/?release=releasing-the-full-suite-of-application-apis)。此次为官方文档与本地代码核对，没有执行真实图像或音频模型调用。

### 自动路由实现与验证

参考 [Agent Skills 官方接入指南](https://agentskills.io/client-implementation/adding-skills-support)与 [Anthropic 的渐进加载实践](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)：先让模型看到能力目录，由模型选择，再加载选中的完整说明。当前聊天服务采用结构化选择请求适配该过程，而非新增通用文件执行工具循环。

选择请求优先使用目录中可用的 Flash，关闭思考并打开 JSON Output，输出限制为 512 tokens。JSON 结果包含技能 ID、参考文件列表及一句意图概括。仅接受已发现的技能和该技能目录内已枚举的参考文件；未知 ID、越界路径、重复资源、无效或截断的 JSON 均回退到通用模式。手动固定时跳过选择请求，并加载该技能的小规模参考资料。

`GenerationOptions.json_output` 控制模型请求中的 `response_format`，具体格式依据 [DeepSeek JSON Output 文档](https://api-docs.deepseek.com/guides/json_mode/)。选择请求与最终回答分别记录，均计入总用量；结构化选择请求不会因达到长度上限而扩展到大输出预算。路由不可用时保留诊断错误、展示回退提示并继续回答。离线预览不会声称已经完成语义选择。

每轮 `skill_routing` 记录模式、所选技能、参考文件、意图概括、状态及实际选择模型。`skill` 继续记录实际加载文件和版本，默认自动判断不显示模式选项或输入框标签；仅手动固定时显示可关闭的技能标签。实际使用技能仍显示在回答元信息与诊断中。自动模式每轮重新判断，使用最近四轮与上轮实际技能理解延续任务；旧技能说明不继续注入。

八项自动化路由测试验证上下文传递、切换退出、手动覆盖、参考文件校验、失败回退、旧数据兼容和离线行为；测试替身验证的是调用与数据流。另对真实 Flash 执行七个合成语义选择场景，结果见 `data/delivery-archive/validation/skill-routing-validation.json`（本地归档），不将其视为泛化准确率保证。

## 本地账号与个人记忆

`infrastructure/accounts.py` 管理 PBKDF2 密码校验、进程内登录令牌、按用户隔离的应用实例，以及 SQLite 档案／记忆存储。HTTP-only、SameSite=Strict cookie 标识登录会话；服务重启后需要重新登录，账号数据保留。`accounts.sqlite3` 保存账号，`users/<id>/` 保存各自会话、文档、笔记、诊断和 `memory.sqlite3`。

访客通过每次页面加载生成的新随机标识访问临时目录，离开页面发送清理请求；未正常关闭的临时目录会在后续请求时按一小时期限清理。访客没有 MemoryStore，不进行个人记忆提取或注入。进行中的请求保留临时目录租约，避免离开时删除正在使用的文件。

登录后的每轮回答读取档案及已确认、适用当前技能的记忆，控制在 12000 字符内；生成后仅从本轮用户陈述提取候选。候选标记为未确认，来源记录会话与轮次；个人设置保存后确认并生效，逐条修改和删除在下轮读取时生效。`GET/PUT /api/profile` 为账号专属接口，访客返回 403。

当前账号与记忆测试覆盖账号隔离、登录校验、访客无记忆、候选确认和删除；浏览器已验证访客刷新清空、档案刷新恢复、注销及再次登录找回聊天。

## 阅读笔记压缩的预算与停止条件

只有最终回答（purpose=answer）可在达到输出上限后扩大预算。材料笔记、整合笔记、路由和记忆提取不扩展输出预算。整合笔记使用 JSON summary，按照总字符预算扣除分隔符后给各输入段分配配额；每段必须返回非空、未截断、短于输入且不超过配额的摘要。

不满足约束时，从原始笔记重新纠正一次，模型调用预算保持不变；仍不合格即触发现有原文证据回退。不存在递归整合变长的循环。缓存版本更新为 notes-v2，读取缓存时再次验证字符长度。真实受影响请求的 8 段笔记复核结果见 compaction-validation.json（仅保存长度与调用指标，不复制论文内容）。


## 聊天布局与回答操作（2026-11-25）

`web/static/chat-layout.css` 负责聊天页与空白首页的布局；二者使用同一条 800px 最大宽度的阅读栏。空白首页展示居中的问候、输入框和三个建议入口，发送后进入底部输入框布局。聊天滚动容器占满主区域，消息列居中；滚动跟随仍遵循用户是否主动向上翻阅。

顶部的诊断和导出收进更多菜单，模型在输入框选择器展示。回答工具栏提供复制、最后一轮重新生成以及更多信息菜单。无内容的执行步骤隐藏，时间、模型和诊断放入更多信息。访客不显示诊断入口。

重新生成请求为 `POST /api/sessions/{id}/regenerate`，携带当前最后一轮的 `run_id` 和生成选项。后端在会话锁内校验版本，使用最后一轮问题、附件和之前的历史重新生成，成功后替换最后一轮并在 `previous_answers` 保留旧版本；失败保留数据库中的原回答和待发送附件。重新生成不会再次提取记忆。

本次验证：75 项 Python 测试、12 项 Node 测试通过。浏览器与电脑操作工具均因运行环境的 kernel assets 路径不可用而未能启动，本次未完成桌面和窄屏的视觉复核。


## 设置与内置技能目录

侧栏底部只保留账号入口，登录用户菜单提供个人设置、设置和退出登录；访客菜单提供登录与设置。设置保留一般、外观、回答，并增加只读的技能页。技能目录来自现有 `/api/skills`，展示内置技能及用途；实际选择仍在输入框加号菜单中进行。

`web/static/settings-layout.css` 统一侧栏、账号菜单和设置类窗口的标题、留白、按钮与 SVG 关闭图标；窄屏设置页使用顶部横向页签。关闭设置时焦点返回账号按钮，避免定位到已隐藏的菜单入口。

本次未加入自定义技能新增、编辑或启停功能。前端12项测试、脚本语法和页面结构检查通过；浏览器预览工具仍因 kernel assets 路径错误无法启动，视觉复核未完成。


## 可展开侧栏与页面外框

桌面端收起侧栏后保留72px图标栏，提供展开、新对话、搜索与账号入口。展开按钮复用原 `sidebar-hide`，根据状态切换名称；搜索会先展开侧栏再打开搜索框。展开状态沿用本地偏好保存方式，账号弹层在窄栏右侧打开。窄屏沿用可隐藏的抽屉，不占用聊天宽度。

`web/static/shell.css` 负责页面外框：主聊天面板、展开侧栏、菜单和设置弹层使用统一的圆角与表面颜色。主面板保留原有内部滚动，不改变阅读列或流式回答跟随策略。前端12项回归测试及脚本语法检查通过。


## 本地字体

`web/static/typography.css` 加载本地 Inter 可变字体与 MiSans 的 Regular、Medium、Semibold 三个字重。英文与数字优先用 Inter，中文回退到 MiSans；普通正文16px，菜单14px，标题500–600字重。小字/大字偏好继续生效，代码块与 KaTeX 使用各自原有字体。

字体文件位于 `web/static/fonts`，来源地址及 SHA-256 记录在 `sources.json`，附 Inter 与 MiSans 授权文件。MiSans WOFF2 从小米官方字体包直接提取，未修改字体；项目打包包含这些资源。字体通过本机服务提供，不依赖页面访问外部字体服务。


## 按对话保存模型选择

前端模型列表只展示具体模型，不再展示“默认模型”。新建会话在 Flash 可用时使用 `deepseek-flash`；离线预览使用可用的预览模型。历史 `auto` 选项在界面中解析为 Flash，已明确选择的模型保持原样。

切换模型立即通过 `PATCH /api/sessions/{id}` 的 `{model:模型ID}` 保存，无需先发送消息；再次打开会话时从持久化选项恢复。新会话的 Flash 选择独立于其他会话。保存失败时界面恢复原选择并显示错误，避免显示选择与持久化状态不一致。本次78项Python、15项Node测试通过。


## 圆角下拉菜单

`web/static/js/select-menu.js` 为页面内的模型与偏好下拉框提供统一的圆角列表。原生 select 保留为选项、值与 change 事件的数据源并隐藏，选项浮层挂载到 body，避免主面板圆角裁切；可使用方向键、Home/End、Enter、Escape 和 Tab。弹层随视口可用空间向上或向下打开，滚动外部容器、切换设置页或关闭设置时收起。禁用状态、多语言标签、历史模型恢复和保存失败回滚仍与原逻辑同步。

删除对话使用 `confirm-dialog.js` 的站内极简圆角弹窗，只显示问题、取消和删除。取消、Escape 或点击遮罩不会删除，只有明确点击删除才提交删除请求。


## 账号级自定义技能（2026-11-26）

统一管理入口位于左侧窄栏；设置和加号不再展示技能目录。内置技能来自项目目录，个人技能来自账号数据目录；访客无个人写入权限。`PersonalSkills` 在调用开始时产生快照，正文和参考资料按选择加载，保存采用临时文件与原子替换；内置 Skill YAML 使用 PyYAML 安全解析。

API：GET/POST `/api/skills`，GET/PUT/DELETE `/api/skills/{id}`，GET `/api/skills/{id}/export`，POST `/api/skills/import`。GET 列表包含内置和个人技能及 enabled 状态，自动路由只接收已启用项；导入导出兼容 SKILL.md 与文本 references 的标准目录。自定义技能ID与显示名称分离，重命名不会更换ID。

个人包保留名称、用途、说明、参考文本和启用状态。导入不解压到文件系统，不接受路径穿越、重复文件、脚本或超量包。只读内置技能通过“复制为个人技能”编辑。每轮保留加载文件哈希；失效固定在读取或发送时清除。

验证：84项Python、15项Node测试通过；浏览器隔离账号实际创建、停用、启用、手动固定成功，并确认加号中不再有技能列表。截图 `skill-library.jpg`。


## 任务控制（2026-11-26）

`application/tasks.py` 管理每个账号、每个会话的后台任务，`application/cancellation.py` 提供取消令牌。聊天请求在独立工作线程执行，浏览器连接断开后仍可查询状态；每个会话同时只允许一个任务。`tasks/{session_id}.json` 原子保存最新任务的原始请求、部分回答、状态、阶段参数和耗时，不在会话历史里插入失败的半条回答。

状态依次为 running、stopping、stopped / failed / completed。停止通过令牌关闭当前 HTTP 连接、停止后续材料处理和重试；只有工作线程实际结束后才显示“已停止”。连接建立阶段最多等待10秒；已经完成的记忆写入与材料缓存保留。诊断记录区分 stopped 和 error。

API：GET `/api/sessions/{id}/task`；POST `/api/sessions/{id}/stop` 携带 task_id；POST `/api/sessions/{id}/recover` 携带 task_id 和 mode（continue / retry）。messages、regenerate、recover 均接受 request_id，流中增加 task 和 heartbeat 事件，最终 done 包含任务状态。失败详情在 task.error / error_params 中。任务API沿用账号隔离；公开状态不返回内部 request。

“继续回答”把已经输出的内容作为前文交给模型，从断点接着生成，最终合并为一个回答；这不是供应商推理状态的恢复。模型获得前文末尾12000字符，完整前文仍保留。“重新尝试”使用原问题、附件和参数重新开始。材料阶段失败时会复用已成功缓存的笔记。服务重启后未完成任务标记为 taskInterrupted，可恢复；登录用户刷新页面可以查看后台进度，访客重新进入仍按临时聊天规则清除。

`web/static/js/task-controls.js` 负责状态查询、停止、恢复、每秒耗时更新。已有流式渲染继续负责正文。会话读取使用SQLite已提交快照，不再等生成锁，以便刷新后立即恢复控制。成功恢复后只提交一次会话轮次；重新生成失败保留原回答。

验证：90项Python与15项Node测试通过，包含真实本地SSE连接中断、停止后无重试、失败重试、继续合并、任务冲突、服务重启检查点、生成期间读取会话。浏览器隔离账号验证了停止、刷新恢复、刷新后停止以及继续完成。未增加场景评测。


## 用户消息复制与编辑（2026-11-26）

`views.js` 在用户气泡下方渲染复用的SVG复制按钮和铅笔编辑按钮。复制保留原始换行；编辑在原位置展开圆角文本框，支持取消、Escape及发送。桌面鼠标悬停或键盘焦点时显示操作栏，触屏常显。生成期间禁用编辑，复制仍可使用。

POST `/api/sessions/{id}/edit` 携带 turn_number、run_id、original_question、message 和 options，走现有后台任务管理和流式输出。会话锁内核对目标轮次与原始版本；仅使用目标之前的文本历史重新生成，沿用原附件，不消耗输入框中的待发送文件。成功后替换目标轮次及后续文本历史；原目标与后续轮次保存在新轮次的 previous_answers / following_turns 中，随导出保留。失败或取消不提交改动，恢复任务仍指向原编辑轮次。导入对话没有run_id时通过轮次与原问题校验，同样可以编辑。

新增5项后端回归覆盖历史上下文重建、失败保留与继续、附件和待发送文件隔离、过期编辑校验以及导入消息编辑。浏览器隔离环境验证复制原文、取消还原、历史消息编辑、后续替换与SVG对齐，无控制台错误。


中断回答工具栏改用与正常回答一致的SVG图标：复制、重试、继续回答（三角播放图标）；停止按钮也改为方形图标。图标保留本地化title与无障碍名称。15项前端回归通过，浏览器验证了停止、复制、打开更多、继续及再次停止。


## 黑白灰视觉主题（2026-11-26）

全站自有样式采用中性色：主题强调色使用 --ink，头像、技能标签、选中项、附件、引用、代码块、设置开关及诊断页均移除绿色。亮暗主题共享 surface / panel / line / ink / muted 色彩角色，开关滑块使用 surface，确保暗色主题打开状态可辨识。播放与停止图标统一为空心线框，播放键沿用1.6px线宽。

15项前端回归通过；扫描自有CSS颜色确认没有非中性色，浏览器复核亮暗模式的工具栏、头像、设置和开关，无控制台错误。


侧栏响应式阈值调整为520px：521px及以上收起后保留72px图标栏，520px及以下使用隐藏抽屉。同步shell.css、styles.css和interface.js的侧栏条件；首页高度交给外框布局，避免中等窗口额外溢出。浏览器复核725px窄栏显示及展开收起、390px抽屉入口，15项前端测试通过。


## Web Agent更名与设置行布局

分发名及命令为web-agent，模块为web_agent。测试、包资源和启动说明同步更名，新配置使用WEB_AGENT_DATA_DIR / PORT / SYSTEM_PROMPT，兼容读取旧INTERVIEW_键。浏览器偏好兼容旧名称，数据目录保持原样；全局Python及虚拟环境均已重新安装。外层本地根目录由用户手动重命名，不作为包名或启动依赖。

设置页使用内容区容器查询，不足380px时标签与下拉框上下排列。移除中等窗口强制下拉框100%宽度的规则。95项Python、15项Node回归通过，浏览器验证725px与390px设置页均无横向溢出。


## 第一期图片问答（2026-11-26）

MediaStore保存账号数据目录下的图片原件及元数据，DocumentLibrary保留统一的doc_附件ID接口。Pillow验证真实格式、像素及解码，限制每份20MB、4000万像素，支持PNG/JPEG/WebP。生成256px缩略图用于界面；模型请求使用最大边2048px的JPEG副本，原件保留供导出。图片不进入文本分段和向量索引。

消息历史保存附件ID；生成时把当前活跃历史的图片引用展开为文字加image_url内容块。编辑早先消息不会带入其后消息的图片。GenerationRunner检查模型能力，Pro含图片时切换到Flash，禁止静默降级丢图；请求故障直接保留为可恢复任务。停止、继续、重试、重新生成沿用原附件。FileRuns递归省略data:image编码，避免原图进入诊断日志。

前端支持加号选择、输入框粘贴图片及拖入文件，显示上传阶段与失败重试；附件卡片有缩略图、发送前移除与点击预览。访客和账号继续沿用原有存储隔离。导入导出同时携带图片原件，图片格式由实际内容校验。

新增图片回归覆盖上传校验、模型内容块、追问、历史编辑、停止与继续、失败恢复、模型能力切换、导入导出、同内容去重及账号隔离。真实Flash测试识别红色矩形；浏览器隔离服务验证加号上传、预览、粘贴、移除与连续消息，无控制台错误。拖拽使用浏览器原生文件事件，本次未做自动拖拽操作验证。

第一期最终验证：104项Python、15项Node测试通过；本地8788服务已验证图片上传、预览及模型能力接口。
