"""Optional Su Luo lighting and close-up camera for an existing loose project.

Read the local verified inputs. Start one client with a temporary resource root
ahead of the original one. No source file, model, texture or cache is patched
in place. The client's normal diagnostic files stay in the project.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from port.desktop.scene.packed import assign_string, encode, texture_property
from tools.d3dx9 import compile_fx
from tools.armor import ARMOR, ARMOR_FX, BODY, PROBE, environment

VISUAL = "x9actors/0003/body.visual"
CAMERA = "scripts/common/x9_scene_view.py"
EFFECT = "shaders/std_effects/wf_portrait.fx"
STOCK = b"shaders/std_effects/normalmap_skinned.fx"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_visual(data):
    """Read the typed section layout used by port.desktop.scene.packed.encode."""
    require(data.startswith(b"EN\xa1b\0"), "Expected a packed visual")
    table, sep, raw = data[5:].partition(b"\0\0")
    require(sep, "Missing string table")
    keys = table.decode().split("\0")

    def visit(start, end, depth=0):
        require(start + 6 <= end and depth <= 128, "Invalid section bounds")
        count, own = struct.unpack_from("<HI", raw, start)
        base = start + 6 * (count + 1)
        cursor = base + (own & 0x0fffffff)
        require(cursor <= end, "Truncated section")
        items = []
        result = {"type": own >> 28, "own": raw[base:cursor], "children": items}
        for offset in range(start + 6, base, 6):
            index, field = struct.unpack_from("<HI", raw, offset)
            stop = base + (field & 0x0fffffff)
            require(index < len(keys) and cursor <= stop <= end, "Invalid child span")
            kind = field >> 28
            value = raw[cursor:stop] if kind else visit(cursor, stop, depth + 1)
            items.append((keys[index], kind, value))
            cursor = stop
        require(cursor == end, "Unconsumed section data")
        return result

    return visit(0, len(raw))


def fields(node, key):
    return [v for k, _, v in node["children"] if k == key]


def bind_materials(data, masks, *, hdr=False):
    tree = read_visual(data)
    require(encode(tree) == data, "Visual did not round-trip")
    nodes = [tree]
    for kind in ("renderSet", "geometry", "primitiveGroup", "material"):
        nodes = [child for item in nodes for child in fields(item, kind)]
    seen = set()
    for mat in nodes:
        require(fields(mat, "fx") == [STOCK], "Unknown character effect")
        props = fields(mat, "property")
        require(all(p["own"] != b"specularMap" for p in props), "Mask slot already bound")
        normal, = [p for p in props if p["own"] == b"normalMap"]
        texture, = fields(normal, "Texture")
        key = texture.decode()
        require(key in masks, "Unknown normal map")
        # The X9 mask is read as RGB by our effect through OSE's editable slot.
        mat["children"].append(texture_property("specularMap", masks[key]))
        # The separate plate is all metal. The opposite shoulder, rivets
        # and breastplate are in the body atlas with a per-texel metal mask.
        metal_part = {ARMOR + "_n.dds": ARMOR, BODY + "_n.dds": BODY}.get(key)
        if metal_part:
            diffuse, = [p for p in props if p["own"] == b"diffuseMap"]
            require(fields(diffuse, "Texture") == [(metal_part + "_d.dds").encode()]
                    and masks[key] == metal_part + "_f.dds", "Inconsistent armor maps")
            if hdr:
                mat["children"].append(texture_property("armorEnvironment", PROBE))
        assign_string(mat, "fx", ARMOR_FX if metal_part else EFFECT)
        seen.add(key)
    require(nodes and seen == set(masks), "Incomplete character materials")
    return encode(tree), len(nodes)


def replace_once(text, old, new):
    require(text.count(old) == 1, "Unexpected preview script version")
    return text.replace(old, new)


def camera_script(text, capture):
    # The visible mode and the repeatable check use the same FreeCamera pose.
    # The existing full-body framing and movement tests run before the capture.
    require(capture.isascii() and capture.isalnum(), "Invalid capture prefix")
    helper = """    def close_up():
        eye = (-0.42450318, 1.638, -3.43881898)
        look = (0.02180155, 1.572, -4.08046892)
        delta = tuple(b-a for a,b in zip(eye,look))
        length = math.sqrt(sum(x*x for x in delta))
        pose = Controller(eye, tuple(x/length for x in delta))
        controller.position = pose.position
        controller.yaw, controller.pitch = pose.yaw, pose.pitch
        controller.apply(camera)

"""
    text = replace_once(text, "    actor = None", helper + "    actor = None")
    text = replace_once(text, "        def record(row):", """        def record(row):
            if visible and row['phase'] == 'verified':
                close_up()""")
    text = replace_once(text, "        if down and key == keys.KEY_ESCAPE:", """        if down and key == keys.KEY_P:
            close_up()
        elif down and key == keys.KEY_ESCAPE:""")
    text = replace_once(text, "        elif frames[0] == 150:", f"""        elif frames[0] == 94:
            close_up()
        elif frames[0] == 100:
            bw.screenShot('png','{capture}')
        elif frames[0] == 103:
            controller.reset()
            controller.apply(camera)
        elif frames[0] == 150:""")
    return text


def launcher(text):
    # These replacements operate on a checked temporary copy. The original
    # Start.ps1 retains ownership of its single-client guard and exit checks.
    text = text.replace("$PSScriptRoot", "$env:PORTRAIT_BASE")
    text = replace_once(text, """+ $res + '"'""",
                        """+ $env:PORTRAIT_LAYER + ';' + $res + '"'""")
    text = replace_once(text, "$report = 'practice'", "$report = 'portrait'")
    return replace_once(text, "while ([DateTime]::UtcNow -lt $deadline) {", r"""while ([DateTime]::UtcNow -lt $deadline) {
        if ((Get-Item -LiteralPath "$bin\x9-release.json").Length -gt 0 -and
            (Test-Path -LiteralPath $vars['WF_X9_CAPTURE']) -and
            (Test-Path -LiteralPath $vars['WF_X9_LAYOUT_BMP'])) { break }""")


def prepare(project, work, capture, root=None):
    manifest = ROOT / "WildFire.RestoreKit/data/layout.json.gz"
    rows = json.loads(gzip.decompress(manifest.read_bytes()))["files"]
    checks = {name: digest for name, size, digest, *_ in rows}

    def read(name):
        p = (project / name).resolve(strict=True)
        require(p.is_relative_to(project) and name in checks, f"Unknown input {name}")
        data = p.read_bytes()
        require(hashlib.sha256(data).hexdigest() == checks[name], f"Changed input {name}")
        return data

    layer = work / "res"

    def put(name, data):
        target = layer / name
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as output:
            output.write(data)
        return target

    actor = json.loads(read("res/x9actors/actor.json"))
    require(actor["hero_id"] == 3, "Expected the original Su Luo practice profile")
    masks = {}
    for part in actor["parts"].values():
        binding = part["binding"]
        normal = binding["textures"]["normalMap"]
        mask = Path(binding["original"]["maskMap"]).with_suffix(".dds").as_posix()
        require(read("res/" + normal)[84:88] in (b"ATI2", b"BC5U"), "Expected BC5 normals")
        require(read("res/" + mask).startswith(b"DDS "), "Missing material mask")
        masks[normal] = mask
    for part in (ARMOR, BODY):
        require(part + "_n.dds" in masks, "Unexpected armor profile")
        read("res/" + part + "_d.dds")
    probe = environment(project, work, root)
    if probe:
        put(PROBE, probe)
    print("Shoulder armor: " + (PROBE if probe else "approximate sky (use --root for the original HDR map)"),
          flush=True)
    visual, count = bind_materials(read("res/" + VISUAL), masks, hdr=bool(probe))
    put(VISUAL, visual)
    put(CAMERA, camera_script(read("res/" + CAMERA).decode("utf8"), capture).encode())
    shader = Path(__file__).with_suffix(".fx").read_bytes()
    effect = put(EFFECT, shader)
    headers = {Path(k).name: read(k) for k in checks
               if k.startswith("res/shaders/std_effects/") and k.endswith(".fxh")
               and k.count("/") == 3}
    compile_fx(headers, shader, effect.with_suffix(".1.fxo"))
    headers["wf_armor.fxh"] = Path(__file__).with_name("armor.fxh").read_bytes()
    armor_shader = b"#define WF_ARMOR 1\n#define WF_ARMOR_HDR %d\n" % int(bool(probe)) + shader
    armor = put(ARMOR_FX, armor_shader)
    compile_fx(headers, armor_shader, armor.with_suffix(".1.fxo"))
    script = launcher(read("Start.ps1").decode("utf-8-sig"))
    (work / "Run.ps1").write_bytes(script.encode("utf-8-sig"))
    print(f"Portrait overlay ready. {count} skin groups, {len(masks)} material masks.", flush=True)
    return bool(probe)


def launch(project, check, root=None):
    require(os.name == "nt", "Windows is required to launch the preview")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([powershell, "-NoProfile", "-Command",
                    "if ((Get-Process wf -ErrorAction SilentlyContinue) -or "
                    "(Get-Process bwclient_h -ErrorAction SilentlyContinue)) "
                    "{throw 'A client is already open.'}"], check=True)
    capture = "wfportrait" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix="wf-portrait-") as directory:
        work = Path(directory)
        require(";" not in str(work) and ";" not in str(project), "Unexpected ';' in path")
        hdr = prepare(project, work, capture, root)
        env = dict(os.environ, PORTRAIT_BASE=str(project), PORTRAIT_LAYER=str(work / "res"))
        args = [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", work / "Run.ps1", "-Practice"]
        if check:
            args.extend(["-Check", "-Seconds", "150"])
        subprocess.run(args, env=env, cwd=project, check=True)

    if check:
        out = project / "bin/client/win32"
        report = json.loads((project / "logs/portrait.json").read_text("utf-8-sig"))
        require(report["passed"] and report["loose"] and not report["mountedBag"],
                "Practice validation failed")
        log = (out / "x9-client.log").read_text("utf8", errors="replace")
        require("wf_portrait.1.fxo" in log, "Character effect was not observed")
        require("wf_armor.1.fxo" in log, "Shoulder effect was not observed")
        if hdr:
            require(any("readFile" in line and PROBE in line.replace("\\", "/").lower()
                        for line in log.splitlines()), "The character cubemap was not loaded")
            print("Verified shoulder reflection with the original HDR environment.")
        screenshot, = out.glob(capture + "_*.png")
        dest = project / "logs" / screenshot.name
        screenshot.rename(dest)
        print(f"Verified native portrait {dest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="Existing standalone WildFire.Project")
    parser.add_argument("--check", action="store_true", help="Run hidden and save a PNG in logs")
    parser.add_argument("--root", type=Path, help="Original client/res or its project root for the practice HDR map")
    args = parser.parse_args()
    project = args.project or next((p / "WildFire.Project" for p in (ROOT, ROOT.parent)
                                   if (p / "WildFire.Project/Start.ps1").is_file()), None)
    if not project:
        parser.error("Restore WildFire.Project first or specify --project")
    try:
        launch(project.resolve(strict=True), args.check, args.root)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
