<p align="center"><a href="./README.md">简体中文</a> &nbsp; · &nbsp; <strong>English</strong></p>

# WildFire Rebuild · Local client project

<!-- release:start -->
**Current version `v0.1.1` · Local preview · 2026-12-27**　·　**[Changelog](CHANGELOG.en.md)**　·　[Version policy](CHANGELOG.en.md#version-policy)

Fixed washed-out armor in Su Luo’s close-up and published the path index for 76 archives with 62,729 new mappings.
<!-- release:end -->

Turn a compatible copy of the original *WildFire* (无尽战区) client into a standalone Windows project. Scripts, UI files and scenes live in ordinary directories. Edit a script, close the preview and launch it again to see the change. The client runs without mounting or repacking BAG archives.

**[Quick start](#quick-start)**　·　[X9 toolchain](#netease-x9-toolchain-status)　·　[Project layout (中文)](port/desktop/project/README.md)　·　[Deployment guide (中文)](WildFire.RestoreKit/README.md)　·　[Validation notes](docs/verification.md#english)

| Login screen · `Start.cmd` | Su Luo close-up · [`Portrait.cmd`](Portrait.cmd) |
| --- | --- |
| [![Local login screen preview](docs/media/login.jpg)](docs/media/login.jpg) | [![Su Luo in the practice arena](docs/media/portrait.png)](docs/media/portrait.png) |
| Inspect the layout, input fields and buttons without signing in. | Press P for the close-up or R for a wide view. Use WASD to move, Q / E for height, arrow keys to turn and Esc to exit. |

> **This release is a local preview.** We have verified the login screen, arena, character rendering and free camera. Full combat, recovery of the remaining assets and WorldEditor save compatibility are still open. Combat tests on the original client apply only to that client.

## Quick start

Clone the repository to read the code. Open [docs/en.html](docs/en.html) locally for an offline overview. Select **简体中文** at the top of this page to switch languages.

```powershell
git clone https://github.com/taosaya96/NetEase_WildFire_ReBuild.git
cd NetEase_WildFire_ReBuild
```

To run the preview, use Windows 10/11 x64, Windows PowerShell 5.1, a Direct3D 9 graphics environment and at least 5 GiB of free space. **Bring your own compatible original `client/res` and matching private restore kit.** The repository excludes game packages and the private build overlay.

```text
Workspace/
├── NetEase_WildFire_ReBuild/     This repository
├── WildFire.RestoreKit.zip       Matching kit or complete extracted folder
└── client/res/                   Read-only game assets
```

Run each command from the repository root in PowerShell. Check that each step succeeds before continuing.

```powershell
.\Import-Kit.cmd -CheckOnly
.\Import-Kit.cmd
.\WildFire.RestoreKit\Restore.cmd -Root "..\client\res" -CheckOnly
.\WildFire.RestoreKit\Restore.cmd -Root "..\client\res"
```

- **Custom paths** — Add `-Kit "D:\Archive\WildFire.RestoreKit.zip"` to the first two commands if the restore kit is elsewhere. Set `-Root` to your original game directory.
- **Dependencies** — The importer checks SHA-256 digests for the overlay and dependency archives. Deployment can download and verify missing runtime dependencies. Use `-Offline` to disable downloads or `-NoLaunch` to restore and verify files without opening the client.
- **Preview** — Open `WildFire.Project\Start.cmd` or `WildFire.Project\Practice.cmd`. Run one client at a time. Look for reports under `WildFire.Project\logs`.
- **Reproduce the portrait** — After restoring the project, open `Portrait.cmd` at the repository root. It loads the original model and textures with temporary character lighting, armor reflections and a close-up camera. Requires Python 3.11+ and the system DirectX 9 runtime. `Practice.cmd` keeps its original appearance. See [portrait mode](docs/portrait.md#english).
- **Build from source** — This requires the full research tree, engine sources and build tooling. See [source build instructions in Chinese](WildFire.RestoreKit/README.md#从源码重新编译) for `-FromSource`. Default deployment uses the matching local prebuilt client.

### One prompt for a local AI assistant

> From NetEase_WildFire_ReBuild, follow AGENTS.md to check and import my local restore kit, restore a standalone project from my client/res, install missing dependencies, verify the login and practice previews one at a time, preserve the originals and report both launch paths and results.

## What we verified

| Area | Evidence |
| --- | --- |
| Standalone project | All 50,063 files in the [baseline](WildFire.RestoreKit/data/inputs.json) matched. It includes 50,051 loose assets, 7,446 script modules and 20,099 WAP interface files. |
| Runtime | Both [preview reports](WildFire.RestoreKit/data/verification.json) show `passed=true`, `loose=true` and `mountedBag=false`. |
| Original assets | The preview initially imports 26 archives. The [complete archive index](docs/resource-index/README.en.md) covers 144,809 records in 76 archives. Of these, 141,398 have paths and 3,411 remain unmapped. |
| Combat and editing | The isolated original client showed AI damage and equipment purchases. In a second run, [both logs](docs/verification.md#english) agreed on 15 positive hits totaling 1,409 damage. The standalone project supports preview only. WorldEditor save and reload compatibility remains unverified. |

## NetEase X9 toolchain status

**Three original build and publishing workflows cannot be reproduced with the current inputs. Eight more areas have partial support or still need validation.** These are gaps in this project as of 27 December 2026. The list includes BigWorld and Havok dependencies. The standalone preview runs from loose files and requires neither BAG repacking nor WorldEditor.

### Original workflows blocked by missing inputs

| Component | What works | Missing inputs or next check |
| --- | --- | --- |
| [X9 client build](port/desktop/VERIFICATION.md) | The local client builds on BigWorld 14.4.1. | The NetEase X9 C++ branch matching the shipped `wf.exe` is missing, so the original build cannot be reproduced. |
| [X9 script compiler](port/recover_scripts.py) | Recovered scripts compile with standard CPython 2.7. | The original `.o` build process is unavailable. Top-level bytecode lengths differ in 110 modules. Their behavior needs comparison. |
| [BAG publishing and indexing](docs/resource-index/README.en.md) | Added 62,729 mappings. All nonzero keys in the 27 map archives have paths. | 323 external paths remain missing. Three damaged records have paths and were preserved raw. The original release process is still missing. |

### Partial implementations and open checks

| Component | What works | Missing inputs or next check |
| --- | --- | --- |
| [Asset compilation](port/desktop/README.md) | A BigWorld WorldEditor executable is available. | The editor failed to start the asset compiler. This build lacks `jit_compiler.exe` and needs matching conversion rules. |
| [WorldEditor scene editing](port/desktop/worldeditor.py) | The practice `.chunk` and `.cdata` files can be staged separately. | Entering edit mode is unconfirmed. Edit a copy, save and reopen it, then compare terrain and entity data. |
| [Model and rig export](port/desktop/actors/overlay.py) | The preview reads `.model`, `.visual` and `.primitives` to assemble Su Luo and his weapons. | Re-export from editable art sources still needs to be reproduced. Check skin weights, attachment points and material bindings. |
| [HKX and behavior graphs](port/desktop/scripts/Behavior.py) | The desktop preview samples the original HKX for Su Luo’s idle animation. | Full Havok Behavior integration is missing. Combat transitions, blending and event timing need comparison. |
| [Navigation and collision](port/desktop/scripts/Navigation.py) | Static navigation meshes load and arena ray tests pass. | Reproduce mesh and collision data generation, then verify obstacle avoidance, path smoothing and collision filters. |
| [Shaders and light baking](port/desktop/scene/README.md) | The preview adapts existing lightmaps and provides a portrait shader. | X9 shader stages cannot be loaded directly as BigWorld FXO files. Material compilation, light baking and rendered output still need comparison. |
| [Particle effects](port/desktop/scene/particles.py) | The arena preview supports 24 of 29 particle layers. | Five layers need support for `ModelEffect` or blend modes 9 and 10, followed by a visual comparison. |
| [UI layout and WAP animation](port/desktop/ui/README.md) | The client reads UI templates and draws WAP frames. | The full path from editable layouts to published assets is missing. Frame timing, per-pixel masks and text effects need further work. |

Login SDKs, updates and telemetry are deliberately disabled in the [offline profile](port/desktop/offline_services.md). Local preview tests do not cover those services.

## Code map

| Location | Purpose |
| --- | --- |
| [port/desktop](port/desktop/) | Native client adapters, scenes, characters, UI and tests |
| [port/recover_scripts.py](port/recover_scripts.py) | Entity script recovery and static compilation checks |
| [WildFire.RestoreKit/tools](WildFire.RestoreKit/tools/) | Local import, output verification and source builds |
| [tools](tools/) | Check the repository, existing exports and local practice logs |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, source snapshots and test prerequisites in Chinese |

Run `python -B tools/check_repo.py` with Python 3.11 or newer to validate the source snapshot, manifests and bilingual pages without game files. The expanded code lives under `port/`. The source build reads the checksum-locked `WildFire.RestoreKit/data/sources.zip` snapshot.

## Scope and rights

This is an unofficial project for local research. Use materials you are entitled to access. Game names, images and original assets belong to their respective rights holders. This repository grants no redistribution rights for the original game assets. See the [BigWorld license](notices/BigWorld-LICENSE) and [third-party notices](notices/BigWorld-THIRD-PARTY-NOTICES).
