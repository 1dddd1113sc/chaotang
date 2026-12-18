# Development Guide

## 环境

- Python 3.10+
- Node.js 20+
- pnpm 9+

Python 核心尽量只使用标准库。前端依赖记录在 `web/pnpm-lock.yaml`，桌面壳依赖记录在 `desktop/pnpm-lock.yaml`。

## 运行模式

### Mock API

```powershell
$env:YZG2_API_MOCK = "1"
$env:YZG2_API_TOKEN = "local-dev-token"
py -3 -X utf8 -B -m yzg2_agent.api --port 8641
```

### 前端开发服务器

```powershell
cd web
pnpm install --frozen-lockfile
pnpm run dev
```

### 真实模型

`yzg2_agent/llm_config.py` 优先读取本机保存配置；没有保存配置时读取环境变量：

```powershell
$env:YZG2_LLM_MODE = "direct"
$env:YZG2_LLM_BASE_URL = "https://example.invalid/v1"
$env:YZG2_LLM_API_KEY = "<local-only>"
$env:YZG2_LLM_MODEL = "model-name"
```

`rule` 模式不调用模型；`fallback` 模式会记录主通道失败次数并明确返回降级状态。

## 数据目录

测试和开发必须使用隔离目录：

```powershell
$env:YZG2_ROOT = (Get-Location).Path
$env:YZG2_SAVE_DIR = "$env:TEMP\yzg2-dev\saves"
$env:YZG2_WRITE_ROOT = "$env:TEMP\yzg2-dev\runtime"
$env:YZG2_MEM_DIR = "$env:TEMP\yzg2-dev\memory"
$env:YZG2_JOURNAL = "$env:TEMP\yzg2-dev\world_journal.jsonl"
$env:YZG2_NO_HISTORY = "1"
```

不要在测试中读取、覆盖或清空真实存档、御案、日志和对话史。

## 测试

```powershell
py -3 -X utf8 -B -m unittest discover -s tests -p "test_*.py" -v
```

前端构建：

```powershell
cd web
pnpm install --frozen-lockfile
pnpm run build
```

## 新动作接入清单

1. 在动作注册表中声明动作与所需权限；
2. 编写只针对权威状态的验证器；
3. 编写应用器并返回可审计结算信息；
4. 决定是否耗时、是否跨月以及跨月后的资格变化；
5. 补充额度、幂等与失败回滚测试；
6. 确认前端不会在未落档时显示成功。

## 文档与提交

提交前检查 Diff 中是否存在：

- 真实密钥、URL 中的凭据或本机绝对路径；
- 存档、对话、日志与用户数据；
- 原版游戏文件、表格、图片与音频；
- 未获许可的第三方生成内容。
