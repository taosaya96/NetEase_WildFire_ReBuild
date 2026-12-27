"""Restore named resources from one X9 BAG into a loose BigWorld tree.

Known resource paths are matched with the game's native path hash. BAG rows
whose original names cannot be proved are preserved as opaque files, with a
JSON manifest recording their BAG key and digest.
"""
import argparse
import csv
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path, PurePosixPath
import re
import shutil
import sys

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parents[1]
sys.path.insert(0, str(ROOT))

from port.desktop.bag_keys import valid_relative, _matching_key

_RESOURCE_PATH = re.compile(
    rb"(?i)[a-z0-9_.$%+() -]+(?:[\\/][a-z0-9_.$%+() -]+)*"
    rb"\.[a-z0-9_]{1,12}(?:\.[0-9]+)?"
)
_RESOURCE_TEXT_SUFFIXES = {
    ".py", ".pyc", ".xml", ".json", ".js", ".ts", ".md", ".txt", ".csv",
    ".yaml", ".yml", ".ini", ".cfg", ".def", ".tree", ".model", ".visual",
    ".mfm", ".fx", ".html", ".htm", ".properties", ".options", ".conf",
    ".bat", ".ps1", ".toml", ".rst", ".chunk", ".cdata", ".settings",
    ".nav", ".wp", ".gui", ".animation", ".particle", ".material", ".font",
    ".primitives", ".texanim", ".spacecfg", ".terrain", ".o", ".hkx", ".hkt",
}
_RESOURCE_PAYLOAD_SUFFIXES = {
    ".xml", ".def", ".tree", ".model", ".visual", ".mfm", ".fx", ".chunk",
    ".cdata", ".settings", ".nav", ".wp", ".gui", ".animation", ".particle",
    ".material", ".primitives", ".texanim", ".spacecfg", ".terrain", ".o", ".hkx",
    ".hkt", ".movie", ".py", ".pyc",
}


def _decode_d4dd(record_payload, sidecar, package, relative, assets):
    if not record_payload.startswith(b"D4DD") or len(record_payload) < 8 or len(sidecar) < 4:
        raise ValueError("Invalid D4DD directory record")
    mask = bytes(a ^ b for a, b in zip(record_payload[4:8], sidecar[:4]))
    plain = bytes(value ^ mask[index & 3] for index, value in enumerate(record_payload[4:]))
    lines = [line.rstrip(b"\0") for line in plain.split(b"\n") if line.rstrip(b"\0")]
    if not lines:
        raise ValueError(f"Empty D4DD directory index: {package}/{relative}")
    verified = 0
    for line in lines:
        for codec in ("utf-8", "gb18030"):
            try:
                name = line.decode(codec)
            except UnicodeDecodeError:
                continue
            if not name or name in (".", "..") or "/" in name or "\\" in name:
                continue
            child = f"{relative.rsplit('/', 1)[0]}/{name}" if "/" in relative else name
            bag = assets.bags[package]
            if (_matching_key(child, bag, assets) is not None
                    or _matching_key(child + "/__d__", bag, assets) is not None):
                verified += 1
                break
    if verified < max(1, min(2, len(lines) // 2)):
        raise ValueError(f"D4DD directory names do not match BAG keys: {package}/{relative}")
    return plain


def _package_sidecars(project_root, package, assets):
    """Recover paths and plaintext from original __d__/__Unknown sidecars."""
    package = valid_relative(package).removesuffix(".bag")
    bag = assets.bags[package]
    package_root = (project_root / "client/res" / Path(*package.split("/"))).resolve()
    result = {}
    visited = set()
    stack = [("", package_root / "__d__", 0)]
    while stack:
        parent, index_file, depth = stack.pop()
        if depth > 64:
            raise ValueError(f"BAG directory tree too deep: {package}/{parent}")
        if not index_file.is_file():
            continue
        sidecar = index_file.read_bytes()
        if not sidecar or len(sidecar) > 16 * 1024 * 1024:
            raise ValueError(f"Invalid loose __d__ index: {index_file}")
        index_relative = valid_relative(f"{parent}/__d__" if parent else "__d__")
        index_key = _matching_key(index_relative, bag, assets)
        if index_key is None:
            continue
        record = bag.read(index_key)
        _decode_d4dd(record, sidecar, package, index_relative, assets)
        plain = sidecar
        result[index_key] = (index_relative, sidecar, str(index_file), "verified-loose-d4dd-sidecar")
        for entry in plain.rstrip(b"\0").split(b"\n"):
            if not entry:
                continue
            names = []
            for codec in ("utf-8", "gb18030"):
                try:
                    name = entry.rstrip(b"\0").decode(codec)
                except UnicodeDecodeError:
                    continue
                if name not in names:
                    names.append(name)
            for name in names:
                if name == "__d__":
                    continue
                if "\0" in name or name in (".", "..") or "/" in name or "\\" in name:
                    continue
                relative = valid_relative(f"{parent}/{name}" if parent else name)
                file_key = _matching_key(relative, bag, assets)
                child_key = _matching_key(relative + "/__d__", bag, assets)
                if file_key is None and child_key is None:
                    continue
                if relative in visited:
                    break
                visited.add(relative)
                sidecar_file = (package_root / "__Unknown" / f"{file_key:08X}") if file_key is not None else None
                if sidecar_file is not None and sidecar_file.is_file():
                    loose_payload = sidecar_file.read_bytes()
                    indexed_payload = bag.read(file_key)
                    if indexed_payload.startswith(b"D4DD"):
                        _decode_d4dd(indexed_payload, loose_payload, package, relative, assets)
                        result[file_key] = (relative, loose_payload, str(sidecar_file), "verified-loose-d4dd-sidecar")
                        stack.append((relative, sidecar_file, depth + 1))
                    elif indexed_payload == loose_payload:
                        result[file_key] = (relative, loose_payload, str(sidecar_file), "verified-loose-sidecar")
                child_sidecar = (package_root / "__Unknown" / f"{child_key:08X}") if child_key is not None else None
                if child_sidecar is not None and child_sidecar.is_file():
                    stack.append((relative, child_sidecar, depth + 1))
                break
    checksum_key = assets.key("__check_sum__")
    checksum_path = package_root / "__check_sum__"
    if checksum_key in bag.entries and checksum_path.is_file():
        checksum = checksum_path.read_bytes()
        if bag.read(checksum_key) == checksum:
            result[checksum_key] = ("__check_sum__", checksum, str(checksum_path), "verified-loose-sidecar")
    return result


@lru_cache(maxsize=2)
def _referenced_paths(project_root, assets):
    """Find explicitly package-qualified resource paths and verify native hashes."""
    project_root = Path(project_root).resolve()
    packages = sorted(assets.bags, key=len, reverse=True)
    by_prefix = {package + "/": package for package in packages}
    matches = {package: {} for package in packages}
    ambiguous = {package: set() for package in packages}
    roots = [project_root / "client/game", project_root / "client/res/editor",
             project_root / "research/ENTITIES_PY", project_root / "research/UNPACK3",
             project_root / "wfsrv", project_root / "viewer-webgpu"]
    for source_root in roots:
        if not source_root.is_dir():
            continue
        for base, dirs, files in os.walk(source_root):
            dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", "node_modules", ".venv", "venv"}]
            for filename in files:
                source = Path(base) / filename
                if source.suffix.lower() not in _RESOURCE_TEXT_SUFFIXES:
                    continue
                try:
                    if source.stat().st_size > 12 * 1024 * 1024:
                        continue
                    data = source.read_bytes()
                except OSError:
                    continue
                for match in _RESOURCE_PATH.finditer(data):
                    raw = match.group().decode("ascii", errors="ignore").replace("\\", "/").strip(" ./").lower()
                    if not raw or len(raw) > 320:
                        continue
                    if raw.startswith("client/res/"):
                        raw = raw[len("client/res/"):]
                    elif raw.startswith("res/"):
                        raw = raw[len("res/"):]
                    package = next((value for prefix, value in by_prefix.items()
                                    if raw.startswith(prefix)), None)
                    if package is None:
                        continue
                    relative = raw[len(package) + 1:]
                    if PurePosixPath(relative).suffix.lower() not in _RESOURCE_PAYLOAD_SUFFIXES:
                        continue
                    try:
                        relative = valid_relative(relative)
                        key = _matching_key(relative, assets.bags[package], assets)
                    except ValueError:
                        continue
                    if key is None or key in ambiguous[package]:
                        continue
                    previous = matches[package].get(key)
                    if previous is not None and previous != relative:
                        matches[package].pop(key, None)
                        ambiguous[package].add(key)
                        continue
                    matches[package][key] = relative
    return matches


def candidates_for(project_root, package, assets):
    """Return package paths proved by scene data, manifests and source references."""
    package = valid_relative(package).removesuffix(".bag")
    candidates = set()
    if package == "universes/eg/zd_gangtyztest":
        from port.desktop.scene import load_scene
        scene = load_scene(project_root, assets=assets)
        candidates.update(path for path in scene.resource_paths()
                          if path.startswith(package + "/"))
    if package == "entities":
        manifest = project_root / "research/UNPACK3/entities/_manifest/entities.csv"
        with manifest.open(encoding="gb18030", newline="") as stream:
            for row in csv.DictReader(stream):
                if not row.get("path", "").strip():
                    continue
                relative = valid_relative(row["path"])
                # Directory-list records are addressable BAG resources too:
                # their manifest path is the containing directory's __d__ key.
                if (row.get("kind") != "dlist"
                        and not relative.endswith((".o", ".xml", ".tree", ".def"))):
                    continue
                key = _matching_key(relative, assets.bags[package], assets)
                entry = assets.bags[package].entries.get(key) if key is not None else None
                if (entry and key == int(row["hash"], 16)
                        and entry["offset"] == int(row["offset"])
                        and entry["size"] == int(row["size"])):
                    candidates.add(package + "/" + relative)
    candidates.update(package + "/" + row[0]
                      for row in _package_sidecars(project_root, package, assets).values())
    references = _referenced_paths(str(project_root), assets).get(package, {})
    candidates.update(package + "/" + relative for relative in references.values())
    return candidates


def _entity_dlist_sidecars(project_root, bag, assets):
    """Recover D4DD directory sidecars only when they equal the CSV child set."""
    manifest = project_root / "research/UNPACK3/entities/_manifest/entities.csv"
    if not manifest.is_file():
        return {}
    children = {}
    directories = {}
    with manifest.open(encoding="gb18030", newline="") as stream:
        for row in csv.DictReader(stream):
            raw = row.get("path", "").strip()
            if not raw:
                continue
            relative = valid_relative(raw)
            key = _matching_key(relative, bag, assets)
            entry = bag.entries.get(key) if key is not None else None
            if (entry is None or key != int(row["hash"], 16)
                    or entry["offset"] != int(row["offset"])
                    or entry["size"] != int(row["size"])):
                continue
            if row.get("kind") == "dlist":
                directory = relative[:-len("/__d__")] if relative.endswith("/__d__") else ""
                directories[key] = relative
                if directory:
                    parent, _, name = directory.rpartition("/")
                    children.setdefault(parent, set()).add(name)
            else:
                parent, _, name = relative.rpartition("/")
                children.setdefault(parent, set()).add(name)

    recovered = {}
    for key, relative in directories.items():
        directory = relative[:-len("/__d__")] if relative.endswith("/__d__") else ""
        expected = children.get(directory, set()) | {"__d__"}
        record = bag.read(key)
        if not record.startswith(b"D4DD") or len(record) < 8:
            continue
        body = record[4:]
        prefixes = set()
        for name in expected:
            for codec in ("utf-8", "gb18030"):
                try:
                    encoded = name.encode(codec)
                except UnicodeEncodeError:
                    continue
                if len(encoded) >= 4:
                    prefixes.add(encoded[:4])
                else:
                    for following in expected:
                        if following == name:
                            continue
                        try:
                            prefix = (encoded + b"\n" + following.encode(codec))[:4]
                        except UnicodeEncodeError:
                            continue
                        if len(prefix) == 4:
                            prefixes.add(prefix)
        matches = {}
        for prefix in prefixes:
            mask = bytes(a ^ b for a, b in zip(body[:4], prefix))
            if mask in matches:
                continue
            plain = bytes(value ^ mask[index & 3] for index, value in enumerate(body))
            lines = [line.rstrip(b"\0") for line in plain.split(b"\n")
                     if line.rstrip(b"\0")]
            for codec in ("utf-8", "gb18030"):
                try:
                    names = [line.decode(codec) for line in lines]
                except UnicodeDecodeError:
                    continue
                if len(names) == len(set(names)) and set(names) == expected:
                    matches[mask] = plain
                    break
        if len(matches) == 1:
            recovered[key] = (relative, next(iter(matches.values())), str(manifest),
                              "verified-entity-csv-d4dd-sidecar")
    return recovered


def _existing_output_paths(output, package, bag, assets, sidecar_rows):
    """Recover paths already present in the restore tree after payload verification."""
    package_root = output / Path(*package.split("/"))
    if not package_root.is_dir():
        return {}
    found = {}
    ambiguous = set()
    for path in package_root.rglob("*"):
        if not path.is_file() or "__Unknown" in path.parts:
            continue
        try:
            relative = path.relative_to(package_root).as_posix()
            relative = valid_relative(relative)
            key = _matching_key(relative, bag, assets)
        except (OSError, ValueError):
            continue
        if key is None or key in ambiguous:
            continue
        try:
            payload = path.read_bytes()
            bag_payload = bag.read(key)
        except (OSError, ValueError):
            continue
        sidecar_row = sidecar_rows.get(key)
        if payload != bag_payload and (sidecar_row is None or payload != sidecar_row[1]):
            continue
        previous = found.get(key)
        if previous is not None and previous != relative:
            found.pop(key, None)
            ambiguous.add(key)
        else:
            found[key] = relative
    return found


def restore_package(project_root, package, output, *, extra_paths=(), all_records=False, _assets=None):
    from port.desktop.resource_audit import Assets

    project_root = Path(project_root).resolve()
    output = Path(output).resolve()
    source_res = (project_root / "client/res").resolve()
    if output == source_res or output.is_relative_to(source_res):
        raise ValueError("Output must be separate from the original client/res BAG tree")
    assets = _assets or Assets(project_root)
    package = valid_relative(package).removesuffix(".bag")
    bag = assets.bags.get(package)
    if bag is None:
        raise FileNotFoundError(project_root / "client/res" / (package + ".bag"))

    sidecar_rows = _package_sidecars(project_root, package, assets)
    if package == "entities":
        sidecar_rows.update(_entity_dlist_sidecars(project_root, bag, assets))
    candidate_names = candidates_for(project_root, package, assets)
    candidate_names.update(valid_relative(name) for name in extra_paths)
    keys_to_names = {}
    for name in candidate_names:
        prefix = package + "/"
        if not name.startswith(prefix):
            raise ValueError(f"Candidate is outside BAG {package}: {name}")
        relative = name[len(prefix):]
        key = _matching_key(relative, bag, assets)
        if key is None:
            continue
        if key in keys_to_names and keys_to_names[key] != relative:
            raise ValueError(f"Path hash collision in candidates: {keys_to_names[key]} / {relative}")
        keys_to_names[key] = relative
    for key, relative in _existing_output_paths(output, package, bag, assets, sidecar_rows).items():
        previous = keys_to_names.get(key)
        if previous is not None and previous != relative:
            raise ValueError(f"Existing output path conflicts for {key:08x}: {previous} / {relative}")
        keys_to_names[key] = relative

    manifest_root = output.parent / "unpack-manifests"
    manifest_path = manifest_root / (package.replace("/", "__") + ".json")
    source = bag.path
    source_digest = hashlib.sha256()
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            source_digest.update(block)
    prior_rows = {}
    prior_full = False
    if manifest_path.is_file():
        prior = json.loads(manifest_path.read_text("utf-8"))
        if (prior.get("source_bag_sha256") == source_digest.hexdigest()
                and prior.get("bag_index_entries") == len(bag.entries)):
            prior_full = bool(prior.get("all_records_restored"))
            for row in prior.get("records", []):
                key = int(row["key"], 16)
                resource = row.get("resource")
                if resource and row.get("status") == "verified-decoded-payload":
                    prefix = package + "/"
                    if resource.startswith(prefix):
                        relative = valid_relative(resource[len(prefix):])
                        if _matching_key(relative, bag, assets) == key:
                            previous = keys_to_names.get(key)
                            if previous is not None and previous != relative:
                                raise ValueError(f"Prior manifest path conflicts for {key:08x}: {previous} / {relative}")
                            keys_to_names[key] = relative
    selected_keys = set(bag.entries) if all_records else set(keys_to_names)
    if manifest_path.is_file() and prior_full:
        for row in prior.get("records", []):
            key = int(row["key"], 16)
            if key in bag.entries and key not in selected_keys:
                prior_rows[key] = row
    output.mkdir(parents=True, exist_ok=True)
    unresolved_root = output / "__bag_unresolved__" / package
    manifest_root.mkdir(parents=True, exist_ok=True)
    rows = []
    restored_bytes = 0
    unresolved_count = 0
    for key, entry in sorted(bag.entries.items(), key=lambda item: item[1]["offset"]):
        if key not in selected_keys:
            continue
        relative = keys_to_names.get(key)
        decode_failed = False
        try:
            payload = bag.read(key)  # validates record bounds, stored MD5 and decompression
        except (ValueError, OSError) as exc:
            if not all_records:
                raise
            # Preserve the exact indexed bytes when a damaged record cannot be
            # decoded, rather than silently dropping it or fabricating a name.
            with bag.path.open("rb") as stream:
                stream.seek(entry["offset"])
                payload = stream.read(entry["size"])
            if len(payload) != entry["size"]:
                raise ValueError(f"Truncated BAG record {key:08x}: {exc}") from exc
            target = unresolved_root / f"{key:08x}.record"
            status = "raw-record-preserved; decode failed: " + str(exc)
            decode_failed = True
        source_payload_sha256 = hashlib.sha256(payload).hexdigest()
        payload_transform = None
        if not decode_failed:
            sidecar_row = sidecar_rows.get(key)
            if sidecar_row is not None:
                sidecar_relative, sidecar_payload, sidecar_source, sidecar_kind = sidecar_row
                if relative != sidecar_relative:
                    raise ValueError(f"Sidecar path disagrees with verified candidate for {key:08x}")
                payload = sidecar_payload
                payload_transform = sidecar_kind
            if relative is None:
                if not all_records:
                    continue
                target = unresolved_root / f"{key:08x}.bin"
                status = "decoded-payload; resource path unavailable"
            else:
                target = output / Path(*package.split("/")) / Path(*relative.split("/"))
                status = "verified-decoded-payload"
        resolved_root = output.resolve()
        if not target.resolve().is_relative_to(resolved_root):
            raise ValueError(f"Resolved output escapes destination: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        if relative is not None and not decode_failed:
            for suffix in (".bin", ".record"):
                stale = unresolved_root / f"{key:08x}{suffix}"
                if stale.is_file():
                    stale.unlink()
        digest = hashlib.sha256(payload).hexdigest()
        restored_bytes += len(payload)
        row = {"key": f"{key:08x}", "resource": package + "/" + relative if relative else None,
               "status": status, "stored_size": entry["size"], "decoded_size": len(payload),
               "source_payload_sha256": source_payload_sha256,
               "sha256": digest, "output": target.relative_to(output).as_posix()}
        if relative is not None:
            if (key in sidecar_rows
                    and sidecar_rows[key][3] == "verified-entity-csv-d4dd-sidecar"):
                row["path_evidence"] = "entities CSV path/key/offset/size and exact D4DD child set"
            elif key in sidecar_rows:
                row["path_evidence"] = "exact BAG key and verified loose sidecar"
            else:
                row["path_evidence"] = "native path hash matches BAG index"
            row["payload_source"] = ("verified-entity-csv-d4dd-sidecar"
                                     if key in sidecar_rows
                                     and sidecar_rows[key][3] == "verified-entity-csv-d4dd-sidecar"
                                     else "verified-loose-sidecar" if key in sidecar_rows
                                     else "decoded-BAG-record")
            if key in sidecar_rows:
                evidence_path = Path(sidecar_rows[key][2]).resolve().relative_to(project_root).as_posix()
                if sidecar_rows[key][3] == "verified-entity-csv-d4dd-sidecar":
                    row["path_evidence_source"] = evidence_path
                    row["path_evidence_source_sha256"] = hashlib.sha256(
                        (project_root / evidence_path).read_bytes()).hexdigest()
                else:
                    row["sidecar_path"] = evidence_path
                    row["sidecar_sha256"] = hashlib.sha256(sidecar_rows[key][1]).hexdigest()
            if payload_transform:
                row["payload_transform"] = payload_transform
        rows.append(row)

    rows.extend(prior_rows[key] for key in sorted(prior_rows))
    rows.sort(key=lambda row: int(row["key"], 16))
    all_restored = bool(all_records or (prior_full and len(rows) == len(bag.entries)))
    if all_restored and len(rows) != len(bag.entries):
        raise ValueError(f"Full BAG manifest is incomplete for {package}: {len(rows)} / {len(bag.entries)}")
    named_count = sum(row["status"] == "verified-decoded-payload" for row in rows)
    path_mapped_count = sum(row.get("resource") is not None for row in rows)
    raw_record_count = sum(row["status"].startswith("raw-record-preserved") for row in rows)
    unresolved_count = len(rows) - named_count
    restored_bytes = sum(row["decoded_size"] for row in rows)
    manifest_path.write_text(json.dumps({
        "schema": 1, "source_bag": str(source), "source_bag_sha256": source_digest.hexdigest(),
        "package": package, "entries": len(rows), "bag_index_entries": len(bag.entries),
        "all_records_restored": all_restored,
        "path_mapped_entries": path_mapped_count, "named_entries": named_count,
        "unresolved_entries": unresolved_count, "raw_record_entries": raw_record_count,
        "decoded_bytes": restored_bytes,
        "records": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"package": package, "entries": len(rows), "bag_index_entries": len(bag.entries),
            "all_records_restored": all_restored,
            "path_mapped": path_mapped_count, "named": named_count,
            "unresolved": unresolved_count, "raw_records": raw_record_count,
            "decoded_bytes": restored_bytes,
            "output": str(output), "manifest": str(manifest_path)}


def restore_practice(project_root, output):
    """Restore the practice scene, all referenced BAG resources and entities."""
    from port.desktop.resource_audit import Assets
    from port.desktop.scene import load_scene

    project_root = Path(project_root).resolve()
    assets = Assets(project_root)
    scene = load_scene(project_root, assets=assets)
    grouped = {}
    for resource in scene.resource_paths():
        parts = resource.split("/")
        bag_name = next(("/".join(parts[:count]) for count in range(len(parts) - 1, 0, -1)
                         if "/".join(parts[:count]) in assets.bags), None)
        if bag_name is None:
            raise KeyError(f"No BAG provides scene resource {resource}")
        grouped.setdefault(bag_name, set()).add(resource)

    results = []
    for package, paths in sorted(grouped.items()):
        results.append(restore_package(project_root, package, output, extra_paths=paths))
    # Restore the complete indexed entity archive. Records whose source digest
    # fails validation are preserved raw under __bag_unresolved__ with the
    # exact key and a manifest entry.
    results.append(restore_package(project_root, "entities", output, all_records=True))
    return {"scene": scene.path, "scene_resources": len(scene.resource_paths()),
            "packages": results,
            "named_entries": sum(item["named"] for item in results),
            "unresolved_entries": sum(item["unresolved"] for item in results),
            "decoded_bytes": sum(item["decoded_bytes"] for item in results)}


def restore_all_bags(project_root, output):
    """Restore every .bag index into loose files or explicit opaque records."""
    from port.desktop.resource_audit import Assets
    from port.desktop.scene import load_scene

    project_root = Path(project_root).resolve()
    output = Path(output).resolve()
    source_res = (project_root / "client/res").resolve()
    if output == source_res or output.is_relative_to(source_res):
        raise ValueError("Output must be separate from the original client/res BAG tree")
    assets = Assets(project_root)
    scene = load_scene(project_root, assets=assets)
    grouped = {}
    for resource in scene.resource_paths():
        parts = resource.split("/")
        package = next(("/".join(parts[:count]) for count in range(len(parts) - 1, 0, -1)
                        if "/".join(parts[:count]) in assets.bags), None)
        if package is None:
            raise KeyError(f"No BAG provides scene resource {resource}")
        grouped.setdefault(package, set()).add(resource)

    estimated = 0
    for bag in assets.bags.values():
        with bag.path.open("rb") as stream:
            for entry in bag.entries.values():
                stream.seek(entry["offset"])
                header = stream.read(min(entry["size"], 32))
                if len(header) < 24:
                    estimated += entry["size"]
                    continue
                declared = int.from_bytes(header[20:24], "little") ^ entry["offset"] ^ 0x91BFBFFE
                if declared < entry["size"] or entry["offset"] + declared > bag.table:
                    estimated += entry["size"]
                    continue
                size = declared
                if header[24:28] == b"ZZZZ" and len(header) >= 32:
                    unpacked = int.from_bytes(header[28:32], "little")
                    if 0 < unpacked <= 64 * 1024 * 1024:
                        size = 24 + unpacked
                estimated += size
    free = shutil.disk_usage(output.anchor or output.parent).free
    if estimated + 2 * 1024**3 > free:
        raise OSError(f"Full BAG restore needs about {estimated / 1024**3:.1f} GiB plus 2 GiB headroom; "
                      f"destination drive has {free / 1024**3:.1f} GiB free")

    results = []
    for package in sorted(assets.bags):
        results.append(restore_package(project_root, package, output,
                                       extra_paths=grouped.get(package, ()), all_records=True,
                                       _assets=assets))
    return {"bags": len(results), "bag_index_entries": sum(x["bag_index_entries"] for x in results),
            "path_mapped_entries": sum(x["path_mapped"] for x in results),
            "named_entries": sum(x["named"] for x in results),
            "opaque_or_raw_entries": sum(x["unresolved"] for x in results),
            "raw_record_entries": sum(x["raw_records"] for x in results),
            "decoded_bytes": sum(x["decoded_bytes"] for x in results),
            "estimated_bytes": estimated, "output": str(output), "packages": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="full WildFire project root")
    parser.add_argument("--package", action="append",
                        help="BAG path without .bag; repeat for selected packages")
    parser.add_argument("--practice", action="store_true",
                        help="restore the practice scene, referenced resources and entities")
    parser.add_argument("--all-bags", action="store_true",
                        help="restore all BAG resources; may need about 19 GiB of free space")
    parser.add_argument("--output", type=Path,
                        default=DESKTOP.parent / "build/desktop/worldeditor/res")
    parser.add_argument("--paths", type=Path,
                        help="optional UTF-8 newline-separated fully qualified resource paths")
    parser.add_argument("--all-records", action="store_true",
                        help="restore unnamed BAG rows under __bag_unresolved__/<package>")
    args = parser.parse_args()
    from port.desktop.restore import find_root
    project_root = find_root(args.root)
    extra = []
    if args.paths:
        extra = [line.strip() for line in args.paths.read_text("utf-8").splitlines() if line.strip()]
    if args.all_bags:
        result = restore_all_bags(project_root, args.output)
    elif args.practice:
        result = restore_practice(project_root, args.output)
    elif args.package:
        result = [restore_package(project_root, package, args.output, extra_paths=extra,
                                  all_records=args.all_records)
                  for package in args.package]
    else:
        parser.error("choose --all-bags, --practice, or one or more --package values")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
