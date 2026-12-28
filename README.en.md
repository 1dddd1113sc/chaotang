<div align="center">

# Chaotang · 朝堂

### Five AI ministers. One imperial seal.

[中文](README.md) · [Run the experiment](#the-succession-test) · [Project brief (中文)](docs/PROJECT_BRIEF.md) · [Architecture (中文)](docs/ARCHITECTURE.md)

<img src="docs/assets/chaotang-hero.png" alt="Five ministers await an audience in the imperial court, in an ink-wash panorama" width="100%" />

[![CI](https://github.com/1dddd1113sc/chaotang/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/1dddd1113sc/chaotang/actions/workflows/ci.yml)
[![Pre-release](https://img.shields.io/badge/release-v0.1.0--pre.2-d4af69.svg)](https://github.com/1dddd1113sc/chaotang/releases/tag/v0.1.0-pre.2)
[![License: MIT](https://img.shields.io/badge/License-MIT-d4af69.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3670A0.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883.svg?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![Electron](https://img.shields.io/badge/Electron-desktop-47848f.svg?logo=electron&logoColor=white)](https://www.electronjs.org/)

</div>

> **Yesterday, your chancellor proposed a tax cut. Today, you replaced the chancellor.**
>
> The proposal is still on your desk. Whose advice are you about to approve?

**Chaotang (朝堂)** is an open-source, multi-agent game engine for historical strategy simulations. Five AI ministers use tools to look up facts and draft proposals. You decide whether to approve them. The engine checks what has changed since they were written. **The new chancellor inherits the office, not the signature.**

This is the [`v0.1.0-pre.2` public technical preview](https://github.com/1dddd1113sc/chaotang/releases/tag/v0.1.0-pre.2): reproducible engine source, architecture notes, and verification examples without restricted reference data or original game assets.

> **Keywords**: AI-native games · multi-agent simulation · agent game engine · historical strategy · LLM games · human-in-the-loop · verifiable agents · local-first · open-source game engine

**[Download the Windows x64 portable ZIP](https://github.com/1dddd1113sc/chaotang/releases/download/v0.1.0-pre.2/Chaotang-0.1.0-pre.2-Windows-x64.zip)** · [SHA-256](https://github.com/1dddd1113sc/chaotang/releases/download/v0.1.0-pre.2/Chaotang-0.1.0-pre.2-Windows-x64.sha256)

Extract the entire archive and run `Chaotang\chaotang.exe`. This preview is unsigned. It creates a synthetic demo when no saves exist. Full campaigns and artwork require a [compatible data pack](docs/DATA_PACK.md).

## Character audiences

Select a seat or address a minister by office. If two people share a name, choose their roster ID. Open the quick questions menu, review the prompt, then send it. Character profiles, encounter panels and conversation history can be folded away.

The engine checks the active save, revision and person before answering. A successor has a separate draft. Quick questions read current facts, and proposals still require approval. Full play requires a [compatible data pack](docs/DATA_PACK.md). The [identity tests](tests/test_agent_person_identity.py) use synthetic records.

## The succession test

Run the [public test](tests/test_public_smoke.py) with Python. No API key, game data pack, or player save required.

~~~sh
git clone https://github.com/1dddd1113sc/chaotang.git
cd chaotang
python -X utf8 -B -m unittest discover -s tests -p "test_*.py" -k chancellor -v
~~~

| Same tax cut, different proposer | Engine decision | Temporary save |
|---|---|---|
| Approve the former chancellor’s proposal | Reject it: the officeholder has changed. | Tax tier stays at 2. No new revision. |
| Approve a fresh proposal from the successor | Apply it after the checks pass. | Tax tier drops from 2 to 1. |

Look for `OK`. This test exercises identity checks and save writes with synthetic data. **It does not call an LLM.** We recommend Python 3.12. On Windows, substitute `py -3` for `python` if needed.

## AI NPCs in a world that changes between turns

Ask the chancellor how much silver is in the treasury and you want a number. Ask the minister of war whether to spend it on a campaign and you want a judgment. The court historian, palace secretary, and imperial censor each have a different view. All five ministers share one treasury.

| Design | How it works at court | Source |
|---|---|---|
| **State-grounded AI** | LLM agents use tool calling to look up funds, offices, and characters in the current save. | [Tools](yzg2_agent/tools.py) |
| **Multi-agent simulation** | Consult ministers individually. Their offices shape the facts, memories, and actions available to them. | [Roles](agents.py) · [Memory](yzg2_agent/memory.py) |
| **Human-in-the-loop control** | Review structured proposals separately from dialogue. A minister saying “Done” cannot change your save. | [Approval API](yzg2_agent/api.py) |
| **Action revalidation** | Recheck the proposer, permissions, and current conditions. A revision conflict prevents a stale write. | [Rules](actions.py) · [Save store](save_store.py) |

~~~mermaid
flowchart TD
    A[Minister checks facts and drafts a proposal] --> B{Player decision}
    B -->|Reject| C[Record decision]
    B -->|Approve| D{Check identity and conditions}
    D -->|Stale| E[Request a fresh proposal]
    D -->|Writable action| F[Check revision and update save]
    D -->|Guidance only| G[Show instructions]
~~~

The [project brief (Chinese)](docs/PROJECT_BRIEF.md) outlines the five engine subsystems and open research questions about long-term memory, agent negotiation, and evaluation.

## Try an offline audience

Run this PowerShell snippet from the repository root. `MockLLM` supplies a fixed reply. `remember=False` keeps this exchange out of the conversation history.

~~~powershell
@'
from yzg2_agent import Agent, MockLLM

historian = Agent('shiguan', MockLLM(reply='臣谨录之。'))
result = historian.chat('今日有何可记？', remember=False)
print(result.reply)
print('Pending proposals:', len(result.staged))
'@ | py -3 -X utf8 -B -
~~~

~~~text
臣谨录之。
Pending proposals: 0
~~~

The historian replies, “I shall record it.” To connect a real model, see the [local setup guide (Chinese)](docs/DEVELOPMENT.md). The Python runtime supports OpenAI-compatible APIs, tool calls, server-sent events, and rule-based fallback. Vue 3 powers the web interface, and Electron runs the local service on desktop.

## What ships in this repository

- **Ready to verify:** the succession test, mock dialogue, an API with no saves, action rejection, save conflicts, and rollback. See [CI](.github/workflows/ci.yml) and [public tests](tests/test_public_smoke.py).
- **Bring your own data:** full game state, legacy saves, and game visuals require a [compatible data pack](docs/DATA_PACK.md) you have the right to use. Original game programs, extracted tables, game artwork, and player saves are excluded.
- **Contribute:** interested in character memory, strategy game AI, or agent evaluation? Start with the [architecture](docs/ARCHITECTURE.md) and [contributing guide](CONTRIBUTING.md).

Original code and documentation are available under the [MIT License](LICENSE). This project is independent of third-party game rights holders. Third-party content and trademarks are not covered. See [NOTICE](NOTICE.md) and the [security policy](SECURITY.md).
