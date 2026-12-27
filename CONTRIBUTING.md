# 开发与本地验证

在仓库根目录运行命令。源码可直接阅读，无需恢复原始资源。演示页采用相对路径，双击 `docs/index.html` 或使用本机静态服务器即可。

## 干净克隆

```powershell
python -X utf8 -B tools/check_repo.py
python -X utf8 -B -m unittest port.desktop.ui.test_bindings port.desktop.test_spaces port.desktop.test_api_audit port.desktop.test_literals port.desktop.test_window_profile tools.test_practice tools.test_exports tools.test_portrait tools.test_armor tools.test_sync_release
```

第一条命令使用 Python 3.11 以上的标准库，比较源代码快照与展开文件，核对清单、基线统计、首页引用和双语切换链接。第二条只运行隔离测试。两者均不要求游戏包，不检查实际图形效果。

## Release workflow

### 版本维护

[版本维护规则](CHANGELOG.md#版本维护规则)适用于本地重建工程。官网沿用项目版本，原版客户端、引擎和恢复包格式各自的版本保持独立。

1. 在 [docs/releases.json](docs/releases.json) 的 `unreleased` 中登记已合并的变更。每项填写中英文标题和说明、完整提交号。网站提交另加 `"site": true`。同一提交涉及不同验收环境时，分开记录。
2. 准备发版时，把已验证的条目移到 `releases` 首项的 `changes`。填写 `version`（不带 v）、`date`（YYYY-MM-DD）、`stage`、`summary` 和 `pending`。用一句话概括本次更新，列出仍待验收的范围。保留历次记录。`policy` 存放双语维护规则。
3. 按下面的命令同步。只处理源码仓库时省略 `--site` 和路径。`--write` 会重建 `VERSION`、双语更新日志和静态日志页，更新 README 和 HTML 中的 `release:start` 到 `release:end` 区域。提供网站目录后还会同步网站中的这些内容和 `docs/releases.css`。直接编辑生成文件的修改下次会被覆盖。
4. 检查差异，运行上面的隔离测试和与改动相关的实测，分别审核源码与网站提交。在源码仓库为通过检查的提交创建带注释标签 `vX.Y.Z`，推送该标签和对应提交。网站从 `main` 发布，确认正式首页的版本、简述和中英文日志链接均正确。保留已发布标签，纠错另记。

```powershell
python -X utf8 -B tools/sync_release.py --site ../wildFireIssuesBoard --write
python -X utf8 -B tools/sync_release.py --site ../wildFireIssuesBoard
python -X utf8 -B tools/check_repo.py
python -X utf8 -B -m unittest tools.test_sync_release
```

### Maintaining a release

Follow the [version policy](CHANGELOG.en.md#version-policy). Edit [docs/releases.json](docs/releases.json) in the source repository. Add merged changes to `unreleased` in both languages with full commit IDs. Use `"site": true` for website commits. Move verified entries to the newest release, add the date, stage, summary and open checks, then run the commands above. Omit `--site` and its path for a source-only checkout. Only `--write` changes files. Review both diffs and run the relevant tests before tagging the source commit as `vX.Y.Z`. Verify the live site after publication.

## 配套恢复包与本机测试

先阅读 [使用说明](README.md)。完整私有工具包配套时，可以分别指定解压目录或 ZIP。默认目录布局见首页。

```powershell
.\Import-Kit.cmd -Kit "D:\Archive\WildFire.RestoreKit.zip" -CheckOnly
.\Import-Kit.cmd -Kit "D:\Archive\WildFire.RestoreKit.zip"
python -X utf8 -B tools/check_repo.py --with-kit
python -X utf8 -B -m unittest port.desktop.test_restore_kit port.desktop.ui.test_bindings
.\WildFire.RestoreKit\Restore.cmd -Root "..\client\res" -CheckOnly -Offline
```

导入器只读取已知条目，按仓库内的文件名、长度和摘要逐一确认。已有文件内容不匹配时停止，缺少可选依赖时由部署器处理。`--with-kit` 和恢复包测试需要完整的十个离线依赖包，普通部署只用三项。历史全量回归还要原项目数据、编译器和实际构建产物，参见[验证条件](WildFire.RestoreKit/VERIFICATION.md)。

## 修改引擎与脚本

`port/desktop`、`port/engine/callbacks.py`、`port/native_python.py`、`port/recover_scripts.py`、解决方案和 notices 展开自 `WildFire.RestoreKit/data/sources.zip`。源码模式会把已校验的 ZIP 解到新的工作目录。`port/desktop/README.md` 记录开发工作区的历史布局，其中提到的已生成目录、缓存和研究资料须自行准备。

修改后在单独的开发副本内按以下顺序工作。

1. 检查原版输入，以完整私有工具包执行 `-FromSource -PrepareOnly`，准备源码和工具链。检查 [源码重建说明](WildFire.RestoreKit/README.md#从源码重新编译) 中列出的额外目录。
2. 需要重新制作快照时，用 `python -B port/desktop/make_restore_kit.py --sources-only`。该命令会改写快照和摘要，需要本机配套差异包、`.tmp/bw14` 中的原版许可文件以及适配好的源码。不要用仅更新摘要的方法将未经验证的改动伪装成基线版本。
3. 在新的 `-Work` 与 `-Output` 路径用 `-FromSource` 生成并验证。资源内容改变时，须基于实际新输出重新生成适配清单和私有差异包，更新本地导入器引用的文件长度，并重做登录与练习场检查。
4. 将新的结果与原记录分开保存，保护本机路径和日志。检查 `git status --ignored --short` 与 `git diff --cached --stat`，只提交需要分发的技术文件。
