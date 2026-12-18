# YZG2 AI Court

### Five AI ministers. One memorial desk. Every state change checked by rules and approved by the player.

[![CI](https://github.com/1dddd1113sc/yzg2-ai-court/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/1dddd1113sc/yzg2-ai-court/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-d4af69.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3670A0.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883.svg?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![Electron](https://img.shields.io/badge/Electron-desktop-47848f.svg?logo=electron&logoColor=white)](https://www.electronjs.org/)

**AI Agent game engine · Multi-agent simulation · State-grounded AI · Tool-calling agents · Human-in-the-loop governance**

[中文](README.md) · [Architecture](docs/ARCHITECTURE.md) · [Quick start](#try-a-court-audience)

YZG2 AI Court is an open-source agent runtime for strategy games and interactive simulations. Characters retrieve current state through tools, reason within their role, and prepare structured proposals for review. The model proposes. The rules verify. The player decides.

## From role-play to game action

~~~mermaid
flowchart LR
    A[Read current state] --> B[Role-based reasoning]
    B --> C[Query tools and prepare proposal]
    C --> D[Submit for review]
    D --> E{Player decision}
    E -->|Approve| F[Revalidate and apply state change]
    E -->|Reject| G[Record decision]
    F --> H[Advance game state and clock]
~~~

## Agent architecture for simulation

**Agentic systems · State-grounded AI · Tool calling · Human-in-the-loop · Multi-agent simulation · Observable fallback**

- **Authoritative state.** The model interprets intent and expresses character. Game state and rules determine results.
- **On-demand facts.** Tools expose current state, characters, and available actions.
- **Proposal, then execution.** Approval triggers fresh permission, target, condition, quota, and save-revision checks.
- **Role-bound agents.** Identity, office, memory, and action permissions resolve against the current save.
- **Recoverable saves.** Version checks, atomic writes, snapshots, and rollback prevent partial writes.
- **Observable fallback.** Compatible LLM APIs, a gateway, and rule-based fallback report degraded operation.

Explore game agents, persistent character interaction, human-AI decisions, tool-augmented reasoning, and simulation governance.

## Try a court audience

No API key required. Clone the repository, enter its root folder, then run this offline mock example in PowerShell.

~~~~powershell
git clone https://github.com/1dddd1113sc/yzg2-ai-court.git
cd yzg2-ai-court
@'
from yzg2_agent import Agent, MockLLM

agent = Agent('shiguan', MockLLM(reply='臣谨录之。'))
result = agent.chat('今日有何可记？')

print(result.reply)
print('Staged actions:', len(result.staged))
'@ | py -3 -X utf8 -B -
~~~~

~~~~text
臣谨录之。
Staged actions: 0
~~~~

This reproducible mock example verifies the local agent entry point. A real LLM audience and full game rules require a model configured by the user and a compatible data pack.

## Run the local API and web frontend

In a first PowerShell window, start the mock API:

~~~~powershell
$env:YZG2_API_MOCK = "1"
$env:YZG2_API_TOKEN = "local-dev-token"
py -3 -X utf8 -B -m yzg2_agent.api --port 8641
~~~~

In a second window, start the frontend:

~~~~powershell
cd web
pnpm install --frozen-lockfile
pnpm run dev
~~~~

Open 127.0.0.1:5173. The API defaults to 127.0.0.1:8641.

## Compatible LLMs

Configure the base URL, model name, and API key in local model settings.

~~~~powershell
$env:YZG2_LLM_MODE = "direct"
$env:YZG2_LLM_BASE_URL = "https://your-openai-compatible-host/v1"
$env:YZG2_LLM_API_KEY = "your-key"
$env:YZG2_LLM_MODEL = "your-model"
~~~~

## Technology

**Runtime**　Python · OpenAI-compatible APIs · Tool calling · SSE
**Governance**　Role-based permissions · Player approval · Revision checks · Transactional saves
**Frontend**　Vue 3 · Pinia · Vue Router · Vite
**Desktop**　Electron · Local sidecar · Loopback token handshake
**Persistence**　Versioned saves · Atomic writes · Snapshots · Rollback

## Open-source release

This repository includes the rebuilt source, agent runtime, rules and save layer, Vue frontend, Electron shell, architecture documentation, and public tests. Original game programs, extracted tables, artwork, and player saves are excluded. Without a compatible data pack, mock dialogue and API empty states run. Full game-state data, images, and legacy save loading require a compatible pack supplied by the user.

Public validation covers the Python mock agent, API empty state, action rejection, save revision conflicts, rollback, and a production Vue build.

~~~~powershell
py -3 -X utf8 -B -m unittest discover -s tests -p "test_*.py" -v
cd web
pnpm install --frozen-lockfile
pnpm run build
~~~~

## Project docs

- [Architecture and agent engine](docs/ARCHITECTURE.md)
- [Development guide](docs/DEVELOPMENT.md)
- [Compatible data packs](docs/DATA_PACK.md)
- [Security policy](SECURITY.md)
- [Contributing](CONTRIBUTING.md)

## License and third-party rights

Original code is available under the [MIT License](LICENSE). The project is not affiliated with the rights holders of any research-target game. Third-party names, characters, stories, art, music, configuration data, and trademarks are outside the scope of this license. See [NOTICE](NOTICE.md).
