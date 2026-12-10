# 自动化测试与验证范围

本页只记录公开可核对的测试规模、覆盖与限制，不附个人问卷、私人对话、账号数据、附件或请求诊断。项目操作见[使用指南](user-guide.md)，实现边界见[系统架构](architecture.md)。

## 已有完整回归结果

2026-12-10，在 Windows、Python 3.14.3 与 Node.js v24.22.3 环境中运行全部现有测试：

| 测试集 | 总数 | 通过 | 失败／错误 | 跳过 | 取消 |
|---|---:|---:|---:|---:|---:|
| Python unittest | 201 | 201 | 0 | 0 | 0 |
| Node.js test runner | 33 | 33 | 0 | 0 | 0 |
| **合计** | **234** | **234** | **0** | **0** | **0** |

这是已有回归记录，不是测试函数的静态计数，也不是本次公开整理重新执行的结果。

## 主要覆盖

| 范围 | 核心验证 | 代表性测试 |
|---|---|---|
| Skills | 目录、参考资料、自动／手动选择、个人技能与合法可选字段 | [路由](../tests/test_skill_routing.py)、[个人技能](../tests/test_custom_skills.py) |
| Memory／账号 | 隔离、事实写入、去重、摘要缓存、编辑与失效 | [账号](../tests/test_accounts.py)、[摘要](../tests/test_memory_summary.py) |
| Tool Calling | 单次与连续调用、配对、参数、预算、失败、超时、取消与重试 | [工具循环](../tests/test_tool_calling.py)、[协议适配](../tests/test_tool_adapter.py) |
| Calculator／Search | 安全表达式、搜索配置、API 错误与降级 | [计算](../tests/test_calculator.py)、[搜索](../tests/test_web_search.py) |
| Hybrid RAG | 分块、规格切换、事务回滚、权限、补查、去重与引用 | [检索](../tests/test_retrieval_foundation.py)、[文件工具](../tests/test_file_search.py)、[集成](../tests/test_hybrid_rag.py) |
| Context Compaction | 触发、增量、持久化、历史修改／删除失效、失败回退 | [五项核心场景](../tests/test_context_compaction.py) |
| 会话与任务 | 停止、恢复、历史编辑、模型与附件能力 | [任务](../tests/test_task_control.py)、[编辑](../tests/test_message_edit.py)、[图片](../tests/test_images.py) |
| 前端 | 多语言、模型选择、滚动、搜索控制与工具记录重载 | [搜索 UI](../tests/test_search_ui.mjs)、[控件](../tests/test_search_controls.mjs)、[多语言](../tests/test_i18n.mjs) |

## 运行方式

在项目根目录、已安装依赖的环境中运行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/test_*.mjs
```

自动化测试使用 Mock、临时存储和本地 HTTP 服务，不要求真实模型或搜索密钥。模型 SSE 与浏览器 NDJSON 分别验证，确定性断言关注参数、状态、调用次数、证据身份和副作用。

## 基本运行检查与适用范围

已有隔离启动检查使用临时数据目录、空外部密钥及默认 Hashing，首页、前端入口脚本、身份状态接口均返回 HTTP 200，依赖检查通过。

这些结果支持现有功能与程序契约，不代表所有模型输出都正确，也不构成公网并发或性能基准。Context Compaction 的直接验证以五项核心自动化场景为主；引用标记验证来源身份，具体结论仍需核对原文。神经检索属于可选配置，默认 Hashing 可独立运行。
