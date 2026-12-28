<div align="center">

# 朝堂 · Chaotang

### 五位 AI 大臣，一支朱笔。

[English](README.en.md) · [运行换相实验](#换相实验) · [阅读项目书](docs/PROJECT_BRIEF.md) · [深入引擎](docs/ARCHITECTURE.md)

<img src="docs/assets/chaotang-hero.png" alt="五位朝臣在殿中候旨的水墨长卷" width="100%" />

[![CI](https://github.com/1dddd1113sc/chaotang/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/1dddd1113sc/chaotang/actions/workflows/ci.yml)
[![Pre-release](https://img.shields.io/badge/release-v0.1.0--pre.2-d4af69.svg)](https://github.com/1dddd1113sc/chaotang/releases/tag/v0.1.0-pre.2)
[![License: MIT](https://img.shields.io/badge/License-MIT-d4af69.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3670A0.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883.svg?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![Electron](https://img.shields.io/badge/Electron-desktop-47848f.svg?logo=electron&logoColor=white)](https://www.electronjs.org/)

</div>

> **昨日，丞相上奏请减税。今日，你换了丞相。**
>
> 案上的奏折还在。现在落下朱批，算谁的主张？

**朝堂（Chaotang）**是一套面向历史策略游戏的开源多智能体引擎。五位 AI 大臣可以查国情、答问、拟奏。你决定是否准奏，规则引擎再核对眼下的朝局。**新相有权议税，却不能替前任署名。**

当前为 [`v0.1.0-pre.2` 公开技术预览版](https://github.com/1dddd1113sc/chaotang/releases/tag/v0.1.0-pre.2)：开放可复现的引擎源码、架构文档与验证样例，不附带受限参考数据或原版游戏素材。

> **关键词**：AI 原生游戏 · 多智能体游戏 · Agent 游戏引擎 · 历史策略游戏 · 大模型游戏 · 人机协同决策 · 可验证 Agent · 本地优先 · 开源游戏引擎

**[下载 Windows x64 免安装包](https://github.com/1dddd1113sc/chaotang/releases/download/v0.1.0-pre.2/Chaotang-0.1.0-pre.2-Windows-x64.zip)** · [校验值、首次启动与演示说明](docs/releases/v0.1.0-pre.2.md)

完整解压后运行 `Chaotang\chaotang.exe`。程序未经代码签名。没有存档时会自动创建合成演示档。完整开局及画面需要自备[兼容数据包](docs/DATA_PACK.md)。

## 人物召对

从朝堂点选席位，或输入 `@丞相 国库几何` 点名。重名时可按名册编号召见。点「谕」展开常用问句，确认内容后再传旨。人物小传、场景见闻和本场记录均可收起。

问话时，系统会核对当前存档、版本和人物编号。换任后，前任的口谕草稿独立保存。常用问题从本轮存档取数，明确交办的事项沿用御批流程。完整玩法需要[兼容数据包](docs/DATA_PACK.md)。[人物身份测试](tests/test_agent_person_identity.py)使用合成数据，可单独运行。

## 换相实验

一封奏折，两种结局。用 Python 运行[公开测试](tests/test_public_smoke.py)，不需要模型密钥、游戏数据包或真实存档。

~~~sh
git clone https://github.com/1dddd1113sc/chaotang.git
cd chaotang
python -X utf8 -B -m unittest discover -s tests -p "test_*.py" -k chancellor -v
~~~

| 减税奏折与提案人 | 规则引擎的裁决 | 临时存档 |
|---|---|---|
| 换相后批复前任的旧奏折 | 署名与现任不符，退回重拟 | 税档保持 2，版本不变 |
| 新相重新拟办，经批复与复核 | 允许执行 | 税档从 2 变为 1 |

测试通过会显示 `OK`。它用合成存档验证身份复核与写入，**不调用大模型**。该测试复核真实提案签发与存档应用路径，不覆盖 HTTP 御批接口或御案队列操作。推荐 Python 3.12，Windows 可将 `python` 换成 `py -3`。

## 让 AI NPC 在一个会变化的世界里任职

问丞相“国库还剩多少现银”，要的是账上的数。问兵部“这笔钱该不该用来出兵”，要的是判断。起居注史官、司礼监掌印太监和御史中丞，又各有自己的消息与职分。五位大臣可以各执一词，国库却只有一本账。

| 设计 | 在朝堂上如何体现 | 代码 |
|---|---|---|
| **状态接地** · State-Grounded AI | LLM Agent 通过工具查询国库、官职和人物，区分事实与意见。 | [Tool Calling](yzg2_agent/tools.py) |
| **多智能体模拟** · Multi-Agent Simulation | 各角色分别召对，按职分组织视野、记忆与可提议的动作。 | [角色设定](agents.py) · [记忆](yzg2_agent/memory.py) |
| **人在回路** · Human-in-the-Loop | 把一句建议变成可审阅的奏折。模型不能靠一句“已办妥”改写存档。 | [御案 API](yzg2_agent/api.py) |
| **执行前复核** · Action Revalidation | 重新检查拟办人、权限与条件。版本冲突时拒绝覆盖新进度。 | [规则](actions.py) · [存档](save_store.py) |

~~~mermaid
flowchart TD
    A[大臣查证国情并拟奏] --> B{玩家御批}
    B -->|驳回| C[记录裁决]
    B -->|准奏| D{复核身份与条件}
    D -->|已失效| E[退回重拟]
    D -->|可写动作| F[核对版本并写回]
    D -->|指引类动作| G[给出办理指引]
~~~

[阅读项目书](docs/PROJECT_BRIEF.md)，了解五类引擎，以及长期角色记忆、多智能体协商与 Agent 评测等研究方向。

## 试一次离线召对

在仓库根目录用 PowerShell 运行。史官的回复由 `MockLLM` 预设，`remember=False` 让本次对话不写入历史。

~~~powershell
@'
from yzg2_agent import Agent, MockLLM

historian = Agent('shiguan', MockLLM(reply='臣谨录之。'))
result = historian.chat('今日有何可记？', remember=False)
print(result.reply)
print('待批奏折：', len(result.staged))
'@ | py -3 -X utf8 -B -
~~~

~~~text
臣谨录之。
待批奏折： 0
~~~

**想接入真实模型？** [开发指南](docs/DEVELOPMENT.md)提供本机 API、Vue 界面和 OpenAI 兼容模型的配置方法。运行时支持工具调用、SSE 事件流与规则回退；桌面端使用 Electron 启动本地 Python 服务。

## 开源版包含什么

- **可以直接验证**：换相复核、Mock 召对、空档 API、动作拒绝、存档冲突与回滚。查看 [CI](.github/workflows/ci.yml) 或[测试源码](tests/test_public_smoke.py)。
- **完整体验需另配**：完整国情、旧档读取与游戏画面需要有权使用的[兼容数据包](docs/DATA_PACK.md)。仓库不分发原版程序、提取配置、游戏美术或玩家存档。
- **欢迎参与**：关注角色记忆、策略游戏 AI 或智能体评测？从[引擎设计](docs/ARCHITECTURE.md)和[贡献指南](CONTRIBUTING.md)开始。

原创代码与文档采用 [MIT 许可](LICENSE)。项目与第三方游戏权利人无隶属或授权关系。许可不涵盖第三方内容与商标，详见[权利说明](NOTICE.md)与[安全政策](SECURITY.md)。
