# Contributing

感谢你愿意改进 YZG2 AI Court。

## 提交前检查

请确保改动不引入外部参考资料或私有数据，并至少运行：

```powershell
py -3 -X utf8 -B -m unittest discover -s tests -p "test_*.py" -v
```

修改前端时再运行：

```powershell
cd web
pnpm install --frozen-lockfile
pnpm run build
```

## 设计约束

- 角色智能体不得绕过御案直接修改正式状态。
- 新动作应同时定义权限、验证、应用、耗时与失败恢复语义。
- 精确事实由当前权威状态和只读工具提供，不依赖长提示词记忆。
- 前后端不得把失败、降级或未落档结果表现为成功。
- 涉及时间推进的改动必须保持事务性与可重放性。

## 禁止提交

- 第三方原版程序、反编译或压缩代码、提取配置表与数据包；
- 第三方游戏图片、音频、字体与宣传素材；
- 真实玩家存档、对话记录、姓名、账号、Token、API Key；
- 未经许可的受版权保护内容。

提交 Pull Request 即表示你确认贡献内容有权按本仓库 MIT License 发布。
