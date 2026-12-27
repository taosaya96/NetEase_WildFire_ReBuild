# 验收记录 · Validation notes

[简体中文](../README.md) · [English](../README.en.md) · [English results](#english)

2026-12-27，Windows x64。本次分开核验独立预览工程、原版客户端的隔离测试副本和原项目本地服务端。仓库不包含测试账号、数据库、原版包、运行日志或私有差异包。

## 独立预览工程

- 按[恢复清单](../WildFire.RestoreKit/data/inputs.json)逐一比较 50,063 个文件的大小和 SHA-256，差异为 0。其中 50,051 份为松散资源。初次部署读取 26 个原版包里的 36,477 条记录。
- [启动报告](../WildFire.RestoreKit/data/verification.json)的登录与练习场均为 `passed=true`、`loose=true` 和 `mountedBag=false`。本次实机预览复验记录到 60 个导入、3 条射线命中、角色与相机验证通过，进程退出码 0。
- 运行时未接入完整战斗流程。WorldEditor 保存并重开场景尚未验证。

## 原版资源覆盖

另外从头核对了 76 个原始 BAG 文件的 SHA-256，以及此前导出的 144,809 条记录对应文件的大小和摘要。与已有清单的差异为 0。此核对只说明文件与保存时一致。

| 已有导出的去向 | 已确认路径 | 未确认路径 | 合计 |
| --- | ---: | ---: | ---: |
| 命名松散资源 | 21,969 | 0 | 21,969 |
| 以编号保留的内容 | 0 | 122,837 | 122,837 |
| 校验失败后保留的原始记录 | 2 | 1 | 3 |
| 合计 | 21,971 | 122,838 | 144,809 |

未确认路径中含 76 条零键空记录。`gui/gamma/common/bg/tips_bg.wap` 与缺失的 `gui/gamma/system/battle/multikill/tips_bg.wap` 只有文件名相同，未拿前者替代后者。独立工程的文件数还包括本地适配和生成的文件，不能与全包索引条数相减来推算丢失文件数。

## 战斗验收

原版客户端隔离副本使用独立的本地服务和测试存档。与本次运行画面对应的服务日志记录了练习场、对手、HUD、鼠标普攻请求、12 条 `ai_client_hit` 玩家掉血记录。F2 面板购买衣服 82005 和 82009 后，生命上限为 1,213 → 1,433 → 1,763。尚缺同局 Q/E/R、玩家有效命中、非零伤害统计、装备撤销和换人后继续战斗的完整画面证据。测试结束后客户端退出，五项配置还原，原账号库摘要保持不变。

| 原项目命令或检查 | 结果 |
| --- | --- |
| `python -B -m unittest discover -s wfsrv/legacy/tools/mercury_fake/hub/tests -p "test_practice_*.py" -q` | 引入原项目既有回归样本后重跑，1,016 项全部通过 |
| `practice_combat_probe.py` | 18/18 PASS，协议夹具 |
| `practice_probe.py` 基础、`--hit`、`--talent` | 返回 0，后两项 `seen=[]`，未观测到足以证明业务效果的回包 |
| `--evolution`、`--source-actions`、`--lifecycle-congested` | 返回 0。演化操作 12 项通过，独立的动作检查记录防御 37 → 77 → 37、购买和撤销回执 |
| `--full`、`--equip-hit` | 均为 `PRACTICE PARTIAL`，退出码 1。分别缺少逐接口效果断言和权威装备伤害前后对照 |

这些命令需要原项目的研究材料、服务端和独立测试环境。当前代码仓库仅包含客户端工程工具。完整战斗尚未验收通过。

## English

The standalone preview, an isolated original client and local server protocol tests were checked separately on Windows x64 on 27 December 2026.

- **Standalone project.** All 50,063 baseline files matched their recorded sizes and SHA-256 digests. The project includes 50,051 loose resources. Both launch reports show `passed=true`, `loose=true` and `mountedBag=false`. The repeat arena preview recorded 60 imports, three ray hits, verified actor and camera checks and exit code 0.
- **Original assets.** All 76 archive digests and 144,809 exported records matched the existing manifests. Of the 21,971 records with known paths, 21,969 were exported by name. Another 122,838 records lack verified paths, including 76 empty zero-key entries. Three damaged records remain in raw form, two with known paths. The counts include records outside the standalone preview. A file with the same name in a different directory was not substituted for the missing multikill panel background.
- **Original client only.** The practice HUD, opponent, a mouse attack request and 12 AI damage events were observed. Buying two pieces of equipment raised maximum HP from 1,213 to 1,433 and then 1,763. Five configuration items were restored and the original account database digest remained unchanged. We still need a full run covering Q/E/R, confirmed player hits and damage totals, an on-screen purchase reversal, and continued fighting after switching characters.
- **Protocol fixtures.** All 1,016 practice tests and 18 combat probe assertions passed. The evolution check passed 12 assertions. A separate action test confirmed defense changing from 37 to 77 and back to 37, with purchase and refund acknowledgements. The old `--full` and `--equip-hit` diagnostics returned `PRACTICE PARTIAL` with exit code 1. Neither basic success nor a protocol fixture establishes full native gameplay.
- **Open work.** End-to-end combat, unresolved assets and WorldEditor save and reload compatibility remain unverified.
