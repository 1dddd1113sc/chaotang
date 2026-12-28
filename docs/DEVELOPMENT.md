# Development Guide

## 环境

- Python 3.10+
- Node.js 20+
- pnpm 9+

CI 固定使用 Python 3.12、Node.js 22 和 pnpm 9。开发环境建议采用相同版本，以便复现 CI。

Python 核心尽量只使用标准库。前端依赖记录在 `web/pnpm-lock.yaml`，桌面壳依赖记录在 `desktop/pnpm-lock.yaml`。

## 运行模式

### 本地 Mock API 与前端

以下命令供本机隔离开发使用。API 只监听 `127.0.0.1`，请只使用本机浏览器访问，并使用 Vite 输出的 `Local` 地址。API 默认端口为 `8641`，Vite 默认端口为 `5173`，端口被占用时请以启动输出为准。

PowerShell 窗口一，在仓库根目录启动 Mock API，并将存档、御案、记忆和日志指向临时开发目录：

```powershell
$env:YZG2_ROOT = (Get-Location).Path
$devData = Join-Path $env:TEMP "chaotang-dev"
$env:YZG2_SAVE_DIR = Join-Path $devData "saves"
$env:YZG2_WRITE_ROOT = Join-Path $devData "runtime"
$env:YZG2_MEM_DIR = Join-Path $devData "memory"
$env:YZG2_JOURNAL = Join-Path $devData "world_journal.jsonl"
$env:YZG2_NO_HISTORY = "1"
$env:YZG2_API_MOCK = "1"
py -3 -X utf8 -B -m yzg2_agent.api --port 8641
```

PowerShell 窗口二，在仓库根目录启动 Vite 前端：

```powershell
cd web
pnpm install --frozen-lockfile
pnpm run dev
```

浏览器使用 Vite 打印的 `Local` 地址。Vite 通过 `/api` 代理到 `127.0.0.1:8641`。开发浏览器请求不需要设置 `YZG2_API_TOKEN`。

### 切换到兼容模型

先在本机“模型设置”页面配置服务地址和模型名称，再保存 API Key。`YZG2_API_MOCK=1` 会强制使用 Mock，切换时先停止 API，清除当前 PowerShell 窗口中的 Mock 变量，然后重启：

```powershell
Remove-Item Env:YZG2_API_MOCK -ErrorAction SilentlyContinue
py -3 -X utf8 -B -m yzg2_agent.api --port 8641
```

可用模式为 `auto`、`mock`、`rule`、`direct` 和 `gateway`。`auto` 根据已配置的网关或兼容 API 选择通道，没有模型配置时使用 `RuleLLM`。`rule` 不调用外部模型，`mock` 返回测试用回复。主通道故障时默认启用 `RuleLLM` 回退，可通过 `/api/health` 查看降级状态；`fallback` 是回退行为，不是可选模式。

真实模型也可通过环境变量配置 `YZG2_LLM_MODE`、`YZG2_LLM_BASE_URL`、`YZG2_LLM_API_KEY` 和 `YZG2_LLM_MODEL`。API Key 只存本机模型设置或本机环境变量，不要放进文档、仓库、前端构建产物或命令提交记录。

## 数据目录

测试和开发必须使用与玩家数据分开的隔离目录。以下设置以仓库根目录为 `YZG2_ROOT`，并关闭对话史写入：

```powershell
$env:YZG2_ROOT = (Get-Location).Path
$env:YZG2_SAVE_DIR = "$env:TEMP\chaotang-dev\saves"
$env:YZG2_WRITE_ROOT = "$env:TEMP\chaotang-dev\runtime"
$env:YZG2_MEM_DIR = "$env:TEMP\chaotang-dev\memory"
$env:YZG2_JOURNAL = "$env:TEMP\chaotang-dev\world_journal.jsonl"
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

## Windows x64 预览包

请在未放入外部数据包的公开仓库副本中构建，使用 Windows x64、Python 3.12、Node.js 22 和 pnpm 9。以下命令从仓库根目录运行。

~~~powershell
pnpm --dir web install --frozen-lockfile
pnpm --dir desktop install --frozen-lockfile
py -3.12 -m pip install pyinstaller==6.16.0
py -3.12 -X utf8 -B tools/build_public_portable.py
py -3.12 -X utf8 -B tools/smoke_public_portable.py
~~~

压缩包与校验文件位于 release 目录。启动检查在临时用户目录解压并启动应用，检查演示存档、五席渲染、后台响应和压缩包内容。生成的本机日志和截图仅供排查。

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
