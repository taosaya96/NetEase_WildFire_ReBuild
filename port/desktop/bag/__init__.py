"""Install the optional Win32 X9 reader into a prepared OSE source copy."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
INCLUDE = '''#include "multi_file_system.hpp"
#if defined(_WIN32) && defined(BW_CLIENT)
#include "x9_bag_fs.hpp"
#endif'''
MOUNT = '''\ttempFS = NULL;

#if defined(_WIN32) && defined(BW_CLIENT)
\t// SRC: X9 viewer-webgpu/native_resources.py, package lookup after loose/zip paths.
\tconst wchar_t* x9Res = _wgetenv(L"WF_X9_RES");
\tif (x9Res && *x9Res)
\t{
\t\tFileSystemPtr x9Bags = X9BagFileSystem::create(x9Res);
\t\tif (x9Bags)
\t\t{
\t\t\tfileSystem_->addBaseFileSystem(x9Bags);
\t\t\tINFO_MSG("X9: mounted read-only BAG resources\\n");
\t\t}
\t\telse
\t\t{
\t\t\tERROR_MSG("X9: invalid WF_X9_RES or BAG index\\n");
\t\t}
\t}
#endif'''


# SRC: lib/resmgr/bwresource.cpp::postAddPaths. No archive fallback
# for a loose project even when the parent shell specified a BAG path.
OLD_MOUNT = MOUNT
MOUNT = OLD_MOUNT.replace("if (x9Res && *x9Res)", r'''if (getenv("WF_X9_PROJECT"))
	{
		INFO_MSG("X9: loose project resources only\n");
	}
	else if (x9Res && *x9Res)''')


def apply(src):
    """Idempotently add a last-priority reader, disabled until WF_X9_RES is set."""
    resmgr = Path(src) / "lib/resmgr"
    target = resmgr / "bwresource.cpp"
    before = target.read_bytes()
    newline = b"\r\n" if b"\r\n" in before else b"\n"
    after = before.replace(OLD_MOUNT.encode("ascii").replace(b"\n", newline),
                           MOUNT.encode("ascii").replace(b"\n", newline))
    for patch in (INCLUDE, MOUNT):
        full = patch.encode("ascii").replace(b"\n", newline)
        anchor = full.split(newline, 1)[0] + newline
        if full in after:
            continue
        if after.count(anchor) != 1:
            raise ValueError(f"Unexpected OSE source layout in {target}: {anchor!r}")
        after = after.replace(anchor, full + newline)
    for header in (HERE / "x9_bag.hpp", HERE / "x9_bag_fs.hpp", HERE.parent / "ui/x9_wap.hpp"):
        dest = resmgr / header.name
        contents = header.read_bytes()
        if not dest.exists() or dest.read_bytes() != contents:
            dest.write_bytes(contents)
    if before != after:
        target.write_bytes(after)
