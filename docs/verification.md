# 验收记录 · Validation notes

[简体中文](../README.md) · [English](../README.en.md) · [English results](#english)

2026-12-27，Windows x64。本次分开核验独立预览工程、原版客户端的隔离测试副本和原项目本地服务端。仓库不包含测试账号、数据库、原版包、运行日志或私有差异包。

## 独立预览工程

- 按[恢复清单](../WildFire.RestoreKit/data/inputs.json)逐一比较 50,063 个文件的大小和 SHA-256，差异为 0。其中 50,051 份为松散资源。初次部署读取 26 个原版包里的 36,477 条记录。
- [启动报告](../WildFire.RestoreKit/data/verification.json)的登录与练习场均为 `passed=true`、`loose=true` 和 `mountedBag=false`。本次实机预览复验记录到 60 个导入、3 条射线命中、角色与相机验证通过，进程退出码 0。
- 运行时未接入完整战斗流程。WorldEditor 保存并重开场景尚未验证。

## 原版资源覆盖

[本轮资源索引](resource-index/README.md)覆盖 76 个原包、144,809 条记录。按所属包与键核对后新增 62,729 条映射，部分名称由引用和命名规则推定。3 条损坏记录均已定位，原始记录仍单独保留。

| 去向 | 已有路径 | 无路径 | 合计 |
| --- | ---: | ---: | ---: |
| 非空文件 | 134,988 | 3,178 | 138,166 |
| 目录索引 | 6,327 | 154 | 6,481 |
| 校验信息 | 76 | 0 | 76 |
| 空文件和零键空记录 | 4 | 79 | 83 |
| 损坏记录 | 3 | 0 | 3 |
| 合计 | 141,398 | 3,411 | 144,809 |

复核了原始 BAG、基线内容和新增映射的文件摘要。27 个地图包内的 1,945 条非零键记录均已定位，仍有 323 个外部路径缺失。分包索引和独立预览的构建基线分开统计，静态检查没有验证完整运行效果。

## 战斗验收

两次实测都使用原版客户端的隔离副本、独立本地服务和测试存档。退出后已还原五项配置，原账号库摘要保持不变。以下结果只适用于这套环境。

- **第一局**　画面确认练习场、对手和 HUD 已显示。服务器记录了普攻请求，以及 12 次 AI 命中导致的玩家掉血。F2 面板购买装备 82005 和 82009 后，生命上限从 1,213 升到 1,433，再到 1,763。
- **第二局**　服务端收到了 16 条技能请求，能标注为 Q、E、R 和鼠标左键的分别有 1、2、2、4 条，另 7 条未归类。记录只能确认请求到服，无法判断按键操作者。AI 造成了 6 次玩家掉血。
- **两端逐笔核对**　第二局的 16 条命中记录中，15 条造成正伤害，1 条为零。每次扣血都与当次记录的伤害相符，15 笔正伤害的增量和累计值也与客户端 `practice dmg accum` 完全一致，合计 **1,409 点**。数据来自客户端上报，不能证明服务端独立计算伤害正确。截图未覆盖最终累计值。

还需在同一场实测中核实装备撤销、天赋和增益效果、重置与切换双方角色后的状态清理及继续战斗。

| 原项目命令或检查 | 结果 |
| --- | --- |
| `python -B -m unittest discover -s wfsrv/legacy/tools/mercury_fake/hub/tests -p "test_practice_*.py" -q` | 引入原项目既有回归样本后重跑，1,016 项全部通过 |
| `python -B -u autodev/run_checks.py` | 补齐隔离环境中的既有协议清单和测试库后重跑，109/109 项通过。单跑 `--cellcombat` 仍返回 `PARTIAL`，回归同时核对了 12 项分发条件及 `--source-actions` 的实际回执 |
| `practice_combat_probe.py` | 18/18 PASS，协议夹具 |
| `practice_probe.py` 基础、`--hit`、`--talent` | 返回 0，后两项 `seen=[]`，未观测到足以证明业务效果的回包 |
| `--evolution`、`--source-actions`、`--lifecycle-congested` | 返回 0。演化操作 12 项通过，独立的动作检查记录防御 37 → 77 → 37、购买和撤销回执 |
| `--full`、`--equip-hit` | 均为 `PRACTICE PARTIAL`，退出码 1。分别缺少逐接口效果断言和权威装备伤害前后对照 |

这些命令需要原项目的研究材料、服务端和独立测试环境。当前代码仓库仅包含客户端工程工具。完整战斗尚未验收通过。

## English

The standalone preview, an isolated original client and local server protocol tests were checked separately on Windows x64 on 27 December 2026.

- **Standalone project.** All 50,063 baseline files matched their recorded sizes and SHA-256 digests. The project includes 50,051 loose resources. Both launch reports show `passed=true`, `loose=true` and `mountedBag=false`. The repeat arena preview recorded 60 imports, three ray hits, verified actor and camera checks and exit code 0.
- **Original assets.** The [resource index](resource-index/README.en.md) covers 144,809 records in 76 archives. We verified the archive and file digests. Of the 141,398 mapped entries, 134,988 are nonempty assets. All three damaged records now have paths and remain preserved raw. The 3,411 unmapped records include 76 empty zero-key entries. All nonzero records in the 27 map archives have paths, while 323 external references remain missing. This static audit is separate from the playable preview baseline.
- **First original-client run.** The HUD and opponent were visible. The server logged a mouse attack request and 12 AI hits that reduced player HP. Two purchases via F2 raised maximum HP from 1,213 to 1,433 and then 1,763.
- **Second original-client run.** Of 16 requests, the server labeled one Q, two E, two R and four left clicks. Seven were unclassified. These requests do not identify the operator. The player lost HP to six AI hits.
- **Damage comparison.** Each of the 16 applied events matched the target's HP change for that event. One dealt zero damage. All 15 positive amounts and running totals matched the client counter in order, totaling **1,409 damage**. The server used client-reported damage. This does not validate independent damage calculation. The final counter was verified in the logs only. Five configuration items were restored and the original account database digest remained unchanged.
- **Original project regression.** After supplying the missing local manifests and a separate test database, `python -B -u autodev/run_checks.py` passed 109/109 checks. The bare `--cellcombat` probe returned `PARTIAL`. The suite checked 12 dispatch conditions together with acknowledgements from `--source-actions`.
- **Protocol fixtures.** All 1,016 practice tests and 18 combat probe assertions passed. The evolution check passed 12 assertions. A separate action test confirmed defense changing from 37 to 77 and back to 37, with purchase and refund acknowledgements. The `--hit` and `--talent` probes returned 0 with `seen=[]`. The `--full` and `--equip-hit` diagnostics returned `PRACTICE PARTIAL` with exit code 1. Neither basic success nor a protocol fixture establishes full native gameplay.
- **Open work.** Equipment reversal, talent and buff effects, state cleanup after resets and character changes, and continued combat still require an end-to-end run. Asset recovery and WorldEditor save and reload compatibility remain open.

## 在本地复核 · Reproduce locally

以下脚本只读本机输入，使用 Python 3.11 或更高版本，不会启动游戏。路径为示例。两项检查都需要仓库外的原始材料。请保留原始日志和账号信息在本机。

These read-only commands need Python 3.11 or newer and local evidence outside the repository. Replace the sample directories with your own. Keep logs and account data private.

```powershell
python -B tools/check_exports.py "..\client\res" "..\worldeditor"
python -B tools/check_practice.py "..\practice-run"
```

- [check_exports.py](../tools/check_exports.py) 核对原包和已有导出目录里的 `unpack-manifests` 与 `res`。结果反映文件与已有清单的一致性，无法从未知记录找回原名。
  Compare the original archives and existing exports against their local manifests. This cannot restore missing names.
- [check_practice.py](../tools/check_practice.py) 比较同一局、同一攻击者与目标的 `server.log` 和 `client.after.log`。如果客户端日志是追加写入的，加上 `--client-before "..\practice-run\client.before.log"`，仅在旧日志与前缀完全相同时剔除旧内容。
  Compare one continuous run for a single attacker and target. For an appended client log, supply the previous file with `--client-before`. The tool requires an exact prefix match.
