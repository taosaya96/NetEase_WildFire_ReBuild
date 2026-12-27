<p align="center"><a href="./README.md">简体中文</a> &nbsp; · &nbsp; <strong>English</strong></p>

# WildFire Rebuild · Local client project

Turn a compatible copy of the original *WildFire* (无尽战区) client into a standalone Windows project. Scripts, UI files and scenes live in ordinary directories. Edit a script, close the preview and launch it again to see the change. The client runs without mounting or repacking BAG archives.

**[Quick start](#quick-start)**　·　[Project layout (中文)](port/desktop/project/README.md)　·　[Deployment guide (中文)](WildFire.RestoreKit/README.md)　·　[Validation notes](docs/verification.md#english)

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
- **Reproduce the portrait** — After restoring the project, open `Portrait.cmd` at the repository root. It loads the original model and textures with temporary character lighting and a new camera. Requires Python 3.11+ and the system DirectX 9 runtime. `Practice.cmd` keeps its original appearance. See [portrait mode](docs/portrait.md#english).
- **Build from source** — This requires the full research tree, engine sources and build tooling. See [source build instructions in Chinese](WildFire.RestoreKit/README.md#从源码重新编译) for `-FromSource`. Default deployment uses the matching local prebuilt client.

### One prompt for a local AI assistant

> From NetEase_WildFire_ReBuild, follow AGENTS.md to check and import my local restore kit, restore a standalone project from my client/res, install missing dependencies, verify the login and practice previews one at a time, preserve the originals and report both launch paths and results.

## What we verified

| Area | Evidence |
| --- | --- |
| Standalone project | All 50,063 files in the [baseline](WildFire.RestoreKit/data/inputs.json) matched. It includes 50,051 loose assets, 7,446 script modules and 20,099 WAP interface files. |
| Runtime | Both [preview reports](WildFire.RestoreKit/data/verification.json) show `passed=true`, `loose=true` and `mountedBag=false`. |
| Original assets | The first import uses 26 archives. A separate review of all 76 original archives found 122,838 records without a verified path. |
| Combat and editing | The isolated original client showed AI damage and equipment purchases. In a second run, [both logs](docs/verification.md#english) agreed on 15 positive hits totaling 1,409 damage. The standalone project supports preview only. WorldEditor save and reload compatibility remains unverified. |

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
