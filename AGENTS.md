# AGENTS.md — 项目规则与开发规范

## 项目概述

多品牌 PPT 智能生成系统：用户输入主题（可选上传文档），经 6 个 AI Agent 协同工作，最终输出可下载的 PPTX 文件。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | FastAPI + Uvicorn, Pydantic v2, aiosqlite, websockets |
| 前端 | React 18 + TypeScript + Vite 6 + Tailwind CSS v4 |
| LLM | 多 Provider (OpenAI / Gemini / Anthropic), 支持 fallback |
| 渲染 | Playwright (HTML→PNG), python-pptx (PNG→PPTX) |
| 文档解析 | PyMuPDF (PDF), python-docx (DOCX), 原生 (TXT/MD) |
| 搜索 | Tavily / Exa / DuckDuckGo (multi_engine 策略) |
| 图片 | SiliconFlow (FLUX.1), 失败时回退搜索引擎 |
| 数据库 | SQLite (aiosqlite), 单文件 `data/ppt_agent.db` |

## 项目结构

```
app/
├── agents/          # 6个AI Agent实现（继承 BaseAgent）
│   ├── base_agent.py      # Agent基类：Loop + Context + Permission + Capability
│   ├── intent_agent.py    # 意图分析（主题理解 + 追问）
│   ├── research_agent.py  # 研究分析（搜索 + 摘要）
│   ├── architect_agent.py # 架构设计（大纲 + 主题选择）
│   ├── planning_agent.py  # 规划编排（每页布局 + 资产）
│   ├── design_agent.py    # 设计生成（HTML→PNG→PPTX）
│   └── qa_agent.py        # 质量保障（评分 + 修复）
├── api/             # REST API + WebSocket
│   ├── routes.py          # 所有 HTTP 端点
│   └── websocket.py       # 实时进度推送
├── decision/        # 决策层：能力包、调度器、规划器
├── engine/          # 引擎层：事件循环、上下文、检查点、错误恢复
├── feedback/        # 反馈层：进度追踪、报告
├── models/          # 数据模型：Phase 状态机、Schema、DesignToken
├── perception/      # 感知层：输入标准化、路由、上下文构建
├── tools/           # 工具层：LLM客户端、搜索、文档解析、SVG渲染、PPTX导出
├── config.py        # 全局配置（pydantic-settings，从 .env 读取）
├── orchestrator.py  # 核心编排器：驱动 6 阶段流水线
├── database.py      # SQLite 数据库操作
└── main.py          # FastAPI 应用入口
prompts/             # Agent 提示词（每个 Agent 对应一个 .py 文件）
frontend/src/        # React 前端
cli.py               # 命令行客户端
```

## 生成流水线（6 阶段）

```
INTENT → RESEARCH → ARCHITECT → PLANNING → DESIGN → QA → COMPLETED
```

- 阶段顺序固定，由 `app/models/state.py` 的 `Phase` 枚举定义
- 每个阶段完成后需要用户确认（`waiting_user`），或通过 `auto_advance` 自动推进
- `Orchestrator` 驱动整个流水线，每个阶段调用对应的 Agent

## 关键规则

### 后端

1. **Python 虚拟环境**：必须使用 `.venv\Scripts\pip.exe` 安装依赖，不要使用全局 pip
2. **依赖安装**：`requirements.txt` 中的依赖需要**显式安装**，不会自动生效
3. **异步优先**：所有 I/O 操作使用 `async/await`，Agent 方法、数据库操作、HTTP 调用均为异步
4. **API 路由**：使用单数 `/api/project/{id}`，不是 REST 标准的 `/api/projects`
5. **配置管理**：通过 `.env` 文件 + `pydantic-settings`，所有配置集中在 `app/config.py`
6. **日志**：使用 `app/logging_config.py` 的 `AgentTracer` 做结构化追踪，普通日志用 `logging.getLogger(__name__)`
7. **错误恢复**：LLM 调用失败时自动重试 + fallback 模型切换（`fallback_llm_provider`）
8. **文档解析**：PyMuPDF 解析 PDF，python-docx 解析 DOCX，`.doc` 旧格式需要特殊处理

### 前端

1. **开发服务器**：`npm run dev`，端口 3010，通过 Vite proxy 代理 `/api` 和 `/ws` 到 8000
2. **构建命令**：`npm run build`（先 `tsc -b` 再 `vite build`）
3. **类型检查**：`npx tsc --noEmit`，必须零错误
4. **样式**：Tailwind CSS v4（使用 `@tailwindcss/vite` 插件），不用 `tailwind.config.js`
5. **API 层**：所有 HTTP 请求通过 `services/api.ts` 的 `request()` 函数
6. **FormData 请求**：不设 `Content-Type` header（浏览器自动设 boundary），`request()` 已处理
7. **路由**：react-router-dom v6，页面在 `pages/` 目录

### Agent 开发

1. 所有 Agent 继承 `BaseAgent`，实现 `async def execute(context: dict) -> dict`
2. 提示词集中管理在 `prompts/` 目录，与 Agent 一一对应
3. 每个 Agent 通过 `CapabilityBuilder` 构建能力包，限制工具调用次数
4. `AgentLoop` 实现微回合事件循环，每轮：LLM 调用 → 工具执行 → 结果注入
5. 反幻觉指令 `ANTI_HALLUCINATION_INSTRUCTION` 自动注入每个 Agent

### 数据存储

1. SQLite 数据库：`data/ppt_agent.db`，表 `projects`
2. 项目输出文件：`output/{project_id}/`（slides PNG、uploads 原始文件）
3. 检查点：`checkpoints/` 目录（JSON 文件），用于阶段回退恢复
4. 上传文档解析结果存在 `preferences.uploaded_docs` 字段（JSON）

## 启动命令

```bash
# 后端
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 前端
cd frontend; npm run dev

# 测试
.venv\Scripts\python.exe -m pytest tests/ -v

# CLI 交互
.venv\Scripts\python.exe cli.py
```

## 环境变量

参见 `.env.example`，关键变量：
- `LLM_PROVIDER`：主 LLM（openai / gemini / anthropic）
- `FALLBACK_LLM_PROVIDER`：备用 LLM
- `GEMINI_API_KEY` / `OPENAI_API_KEY`：API 密钥
- `TAVILY_API_KEY`：搜索引擎
- `SILICONFLOW_API_KEY`：AI 图片生成

## 测试

- 框架：pytest + pytest-asyncio（`asyncio_mode = auto`）
- 单元测试：`tests/unit/`
- 集成测试：`tests/integration/`
- 运行全部测试：`.venv\Scripts\python.exe -m pytest tests/ -v`

## 编码规范

1. Python 代码使用 type hints，函数签名明确参数和返回类型
2. 中文注释为主，变量名使用英文
3. 新增 Agent 时：实现类 + 提示词 + 注册到 Orchestrator
4. 新增 API 端点时：在 `routes.py` 中添加，更新前端 `api.ts`
5. 新增前端页面时：放在 `pages/` 目录，注册到 `App.tsx` 路由

## 文件管理

1. **禁止在项目根目录创建临时测试脚本**（如 `_test_*.py`、`_run_*.py`），测试放 `tests/` 目录
2. 临时调试脚本用完后立即删除
3. 不主动创建 `.md` 文档文件（README、CHANGELOG 等），除非用户明确要求
4. 输出文件统一在 `output/` 目录，不要散落在根目录

## Windows 环境注意

1. Shell 是 PowerShell，**不支持 `&&`**，使用 `;` 分隔多条命令
2. Python 虚拟环境路径：`.venv\Scripts\python.exe`（不是 `.venv/bin/`）
3. pip 安装：`.venv\Scripts\pip.exe install <package>`
4. 路径分隔符：Python 代码中用 `/` 或 `Path()` 对象

## 设计系统

1. **20 种主题**：`app/models/design_tokens.py` 的 `ThemeType` 枚举
2. **27 种布局**：`prompts/planning.py` 定义 `layout_hint`（hero/two_column/three_cards 等）
3. 页面渲染：Design Agent 生成 HTML → Playwright 截图 1280x720 PNG → python-pptx 打包
4. 每页输出一张完整 PNG 图片（当前架构限制）

## 重启规则

1. 后端 Python 代码修改后需要重启 uvicorn 进程
2. 前端代码修改 Vite 会自动热更新，不需要重启
3. `requirements.txt` 变更后需要在 venv 中重新 pip install
4. `.env` 文件修改后需要重启后端

## LLM Fallback 机制

1. 主模型由 `LLM_PROVIDER` 决定，备用模型由 `FALLBACK_LLM_PROVIDER` 决定
2. 当主模型 API 调用失败（超时/502/500）时自动切换到 fallback
3. 可配置分角色模型：`PLANNING_MODEL`（高推理）/ `SUMMARY_MODEL`（低成本），不设则复用主模型
