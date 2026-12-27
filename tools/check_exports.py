"""Read-only inventory of an existing full BAG export, using the original manifests.

Requires Python 3.11+. Never extracts archives, renames files or follows paths
embedded in source_bag. A match establishes consistency with the local manifests.
"""
import argparse
import hashlib
import json
import ntpath
import re
import stat
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path, PureWindowsPath


def require(ok, message):
    if not ok:
        raise ValueError(message)


@lru_cache(maxsize=16384)
def parent_path(base, parent):
    path = (base / parent).resolve(strict=True)
    require(path.is_relative_to(base), "Directory escapes the selected root")
    return path


def local_file(base, name):
    parts = name.split("/")
    reserved = (ntpath.isreserved(name) if hasattr(ntpath, "isreserved")
                else any(PureWindowsPath(p).is_reserved() for p in parts))
    require(not any(x in name for x in ("\\", ":", "\0"))
            and all(p and p not in {".", ".."} and p == p.rstrip(" .") for p in parts)
            and not reserved, "Unsafe manifest path")
    path = parent_path(base, "/".join(parts[:-1])) / parts[-1]
    require(stat.S_ISREG(path.lstat().st_mode), f"Expected a regular file at {name}")
    return path


def verify_file(job):
    base, name, size, digest = job
    path = local_file(base, name)
    if size is not None:
        require(path.stat().st_size == size, f"Size mismatch in {name}")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == digest, f"Digest mismatch in {name}")


def verify_manifest(spec, original, exported, outputs, pool):
    package = spec["package"]
    rows = spec["records"]
    require(spec["schema"] == 1 and spec["all_records_restored"] is True
            and len(rows) == spec["entries"] == spec["bag_index_entries"],
            f"Incomplete manifest for {package}")
    verify_file((original, package + ".bag", None, spec["source_bag_sha256"]))
    counts = Counter()
    keys = set()
    jobs = []
    for row in rows:
        key, status = row["key"], row["status"]
        name, output = row["resource"], row["output"]
        require(re.fullmatch("[0-9a-f]{8}", key) and key not in keys,
                f"Invalid or duplicate key in {package}")
        keys.add(key)
        require(output.casefold() not in outputs, f"Duplicate output in {package}")
        outputs.add(output.casefold())
        if name is not None:
            require(name.startswith(package + "/"), f"Foreign path in {package}")
        counts["mapped" if name is not None else "unmapped"] += 1
        if status == "verified-decoded-payload":
            require(name == output, f"Named output mismatch in {package}/{key}")
            counts["named"] += 1
        else:
            raw = status.startswith("raw-record-preserved;")
            require(raw or (status == "decoded-payload; resource path unavailable" and name is None),
                    f"Invalid record classification in {package}/{key}")
            suffix = "record" if raw else "bin"
            require(output == f"__bag_unresolved__/{package}/{key}.{suffix}",
                    f"Preserved output mismatch in {package}/{key}")
            counts["raw" if raw else "anonymous"] += 1
        if key == "00000000" and row["decoded_size"] == 0 and name is None:
            counts["empty_zero_key"] += 1
        jobs.append((exported, output, row["decoded_size"], row["sha256"]))
    for label, total in (("named", "named_entries"), ("mapped", "path_mapped_entries"),
                         ("raw", "raw_record_entries")):
        require(counts[label] == spec[total], f"Wrong {label} total for {package}")
    require(len(rows) - counts["named"] == spec["unresolved_entries"]
            and sum(job[2] for job in jobs) == spec["decoded_bytes"],
            f"Wrong unresolved count or output size for {package}")
    for _ in pool.map(verify_file, jobs):
        pass
    return counts


def audit(original, export):
    parent_path.cache_clear()
    original = original.resolve(strict=True)
    exported = (export / "res").resolve(strict=True)
    manifests = (export / "unpack-manifests").resolve(strict=True)
    packages = {p.relative_to(original).as_posix()[:-4] for p in original.rglob("*")
                if p.suffix.lower() == ".bag" and p.is_file()}
    require(packages, "No original archives found")
    remaining = set(packages)
    outputs = set()
    totals = Counter()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for path in sorted(manifests.glob("*.json")):
            spec = json.loads(local_file(manifests, path.name).read_bytes())
            package = spec["package"]
            require(package in remaining, f"Unexpected or duplicate manifest for {package}")
            remaining.remove(package)
            totals.update(verify_manifest(spec, original, exported, outputs, pool))
    require(not remaining, f"{len(remaining)} archives have no matching manifest")
    return {"scope": "existing export compared with local manifests",
            "archives": len(packages), "files": len(outputs), **totals}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="Original client/res, including nested BAG files")
    parser.add_argument("export", type=Path, help="Existing export containing res and unpack-manifests")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.original, args.export), indent=2))
    except (OSError, KeyError, ValueError, TypeError) as error:
        parser.error(str(error))
