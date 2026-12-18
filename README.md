<div align="center">

<img src="docs/assets/ai-court-hero.png" alt="五位朝臣候旨的原创国风长卷插画" width="100%" />

# AI 朝堂 · YZG2 AI Court

### 让 AI 大臣读懂国情、上奏建议；每一次落档，皆由规则复核与君主御批。

[![CI](https://github.com/1dddd1113sc/yzg2-ai-court/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/1dddd1113sc/yzg2-ai-court/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-d4af69.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3670A0.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883.svg?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![Electron](https://img.shields.io/badge/Electron-desktop-47848f.svg?logo=electron&logoColor=white)](https://www.electronjs.org/)

**AI Agent 游戏引擎 · 多智能体模拟 · 状态接地 · 工具调用 · Human-in-the-Loop · 人机共治**

[English](README.en.md) · [架构设计](docs/ARCHITECTURE.md) · [快速开始](#亲手试一场召对)

</div>

<br />

> **陛下问：国库可支几何？**
>
> 丞相先读当前国情，权衡利弊，再把建议呈入御案。拟办可以讨论，状态必须验明，写档须等御笔。

这是一个面向策略游戏与智能体研究者的开源 AI 朝堂引擎。它将大语言模型的自然语言推理、游戏规则的确定性状态管理，以及玩家的最终裁决，整合进同一条可追溯的交互链路。

## 当每一位大臣都成为 AI Agent

角色智能体按各自身份与权限读取当局信息，以自然语言奏对，并将可执行建议整理成结构化政务提案。工具提供事实，规则裁定结果，御批决定何时落档。

~~~mermaid
flowchart LR
    A[读取当前国情] --> B[角色判断与奏对]
    B --> C[查询工具与准备拟办]
    C --> D[提交御案]
    D --> E{御笔裁定}
    E -->|准奏| F[规则复核与状态写回]
    E -->|驳回| G[保留裁决记录]
    F --> H[更新朝局与游戏时钟]
~~~

| **状态接地** | **多角色智能体** | **人工监督** | **事务式模拟** |
|---|---|---|---|
| 大臣从当前存档与工具读取事实 | 角色拥有人格、职分、记忆与行动权限 | 提案待批，执行前复核目标和存档版本 | 行动槽、月结、快照、冲突检测与回滚 |

## 前沿架构，落在真实规则里

项目实践 **Agentic Systems、State-Grounded AI、Tool-Calling Agents、Human-in-the-Loop、Multi-Agent Simulation 与 Observable Fallback**。这些能力各司其职，也彼此制衡。

- **权威状态与大模型分离**：存档、规则和游戏时钟负责决定世界状态，LLM 专注理解意图与角色表达。
- **按需取事实**：智能体通过工具读取当前国情、人物名册与可用动作，不依赖静态提示词猜测数字。
- **提案与执行解耦**：拟办进入御案。御批后，动作层重新校验权限、条件、目标、额度与存档版本，再执行状态变更。
- **按角色治理**：职分决定可读信息与可提议动作。身份、记忆与权限随当前存档解析。
- **有迹可循的失败路径**：存档保留快照，版本冲突会拒绝覆盖；事务性月结失败时可以回滚。
- **模型通道可观测**：兼容模型、Gateway 与规则回退可以协同运行，并报告降级状态。

这套架构适合研究游戏 Agent、人机协同决策、长时程角色交互、工具增强推理、模拟治理以及本地优先的 AI 游戏运行时。

## 亲手试一场召对

不需要 API 密钥。先克隆仓库并进入根目录：

~~~~powershell
git clone https://github.com/1dddd1113sc/yzg2-ai-court.git
cd yzg2-ai-court
~~~~

运行这段离线 Mock 召对：

~~~~powershell
@'
from yzg2_agent import Agent, MockLLM

agent = Agent('shiguan', MockLLM(reply='臣谨录之。'))
result = agent.chat('今日有何可记？')

print(result.reply)
print('奏案数：', len(result.staged))
'@ | py -3 -X utf8 -B -
~~~~

~~~~text
臣谨录之。
奏案数： 0
~~~~

这是可离线重现的 Mock 召对，用于体验 Agent 运行时的入口。真实模型召对和完整游戏规则依赖使用者自行配置模型和兼容数据包。

### 启动本地 API 与界面

PowerShell 窗口一：

~~~~powershell
$env:YZG2_API_MOCK = "1"
$env:YZG2_API_TOKEN = "local-dev-token"
py -3 -X utf8 -B -m yzg2_agent.api --port 8641
~~~~

PowerShell 窗口二：

~~~~powershell
cd web
pnpm install --frozen-lockfile
pnpm run dev
~~~~

打开 http://127.0.0.1:5173/。API 默认在 http://127.0.0.1:8641/。

### 接入兼容 LLM

在本机设置 API Base URL、模型名称和 API Key，或者直接从“模型设置”页面填写。模型密钥保存在本机配置中，不要提交到仓库。

~~~~powershell
$env:YZG2_LLM_MODE = "direct"
$env:YZG2_LLM_BASE_URL = "https://your-openai-compatible-host/v1"
$env:YZG2_LLM_API_KEY = "your-key"
$env:YZG2_LLM_MODEL = "your-model"
~~~~

## 工程栈

**Runtime**　Python · OpenAI-Compatible API · Tool Calling · SSE
**Governance**　RBAC · Human Approval · Revision Checks · Transactional Saves
**Frontend**　Vue 3 · Pinia · Vue Router · Vite
**Desktop**　Electron · Local Sidecar · Loopback Token Handshake
**Persistence**　Versioned Saves · Atomic Writes · Snapshots · Rollback

## 开源版范围

本仓库提供重建版源码、AI 运行时、规则与存档层、Vue 前端、Electron 桌面壳、独立架构文档及公开测试，不包含原版程序、配置数据、美术或玩家存档。缺少兼容数据包时，Mock 对话和 API 空态可运行；完整游戏国情、图片和旧档读取需要合规的数据包。

**开源包验证覆盖**　Python Mock Agent、API 空态、动作规则拒绝、存档版本冲突与回滚，以及 Vue 生产构建。
**本机回归**

~~~~powershell
py -3 -X utf8 -B -m unittest discover -s tests -p "test_*.py" -v
cd web
pnpm install --frozen-lockfile
pnpm run build
~~~~

## 深入了解

- [架构设计与 AI 引擎](docs/ARCHITECTURE.md)
- [开发与运行指南](docs/DEVELOPMENT.md)
- [兼容数据包说明](docs/DATA_PACK.md)
- [安全报告方式](SECURITY.md)
- [开源贡献指南](CONTRIBUTING.md)

## 开源与版权

原创代码采用 [MIT License](LICENSE)。项目与其研究目标所涉及的第三方游戏权利人无隶属或授权关系。许可证不涵盖第三方名称、角色、剧情、图像、音乐、配置表与商标，详见 [NOTICE](NOTICE.md)。

<div align="center">

**国情有据 · 上奏有章 · 御批有权 · 游戏有果**

</div>
