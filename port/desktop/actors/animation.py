"""Convert original HKX samples to OSE 14.4.1 type-3 channels, offline."""
import base64
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess

from ..scene.mesh import require


def _sample(root, assets, actor, name, parents):
    node = shutil.which("node")
    require(node, "A local Node.js executable is required for the original HKX reader")
    prefix = "hk/heros/" + actor
    skeleton = prefix + "/CharacterAssets/body.HKX"
    clip = prefix + "/Animations/" + name + ".HKX"
    payload = dict(actor=actor, name=name, parents=parents,
                   skeleton=base64.b64encode(assets.get(skeleton)).decode("ascii"),
                   clip=base64.b64encode(assets.get(clip)).decode("ascii"))
    result = subprocess.run([node, str(Path(__file__).with_name("sample_hkx.mjs")),
                             str(root / "viewer-webgpu")], input=json.dumps(payload).encode(),
                            capture_output=True, timeout=45)
    require(result.returncode == 0, "HKX import failed: " + result.stderr.decode("utf8", "replace")[:1200])
    sample = json.loads(result.stdout)
    sample.update(source=clip, skeleton=skeleton)
    return sample


def _string(name):
    data = name.encode("utf8")
    return struct.pack("<I", len(data)) + data


def _encode(name, sample, drivers):
    # SRC: lib/moo/animation.cpp::itinerantRoot assumes Scene Root is at
    # index 0 and the moving root, here Bip01, is at index 1.
    channels = sample["channels"]
    names = {c["name"] for c in channels}
    require(channels and channels[0]["name"] == "Bip01" and "Scene Root" not in names
            and len(names) == len(channels) and drivers <= names, "Incomplete HKX driving skeleton")
    identity = {"name": "Scene Root", "keys": [[1, 1, 1, 0, 0, 0, 0, 0, 0, 1]]}
    # SRC: lib/moo/animation.cpp::load, lib/cstdmf/binaryfile.hpp. Total
    # time is measured in frame intervals, not the inclusive key count.
    frames = sample["length"]
    output = bytearray(struct.pack("<f", frames - 1) + _string(name) + _string(name))
    output.extend(struct.pack("<I", len(channels) + 1))
    for channel in [identity, *channels]:
        output.extend(struct.pack("<I", 3) + _string(channel["name"]))
        keys = channel["keys"]
        require(len(keys) in (1, frames), "Inconsistent HKX frame count")
        for key in keys:
            require(len(key) == 10 and all(isinstance(x, (float, int)) and math.isfinite(x) for x in key)
                    and abs(math.hypot(*key[6:]) - 1.) < 1e-5, "Invalid HKX transform")
        # SRC: InterpolatedAnimationChannel::load. Type 3 stores scale,
        # position and quaternion with no additional compression parameters.
        for start, end in ((0, 3), (3, 6), (6, 10)):
            output.extend(struct.pack("<I", len(keys)))
            record = struct.Struct("<4f" if end-start == 3 else "<5f")
            for i, key in enumerate(keys):
                output.extend(record.pack(i, *key[start:end]))
        # buildIndex() recreates all three upper-bound arrays on load.
        output.extend(struct.pack("<III", 0, 0, 0))
    return bytes(output)


def idle_animation(root, assets, target, parents, visual, model):
    """Add a looping original IDLE_default action to a new in-memory model."""
    p = assets.packed
    name = "IDLE_default"
    nodes = target + "/" + name
    drivers = {parents[p.value(value, kind)] for render in p.children(visual, "renderSet")
               for key, kind, value in render["children"] if key == "node"}
    sample = _sample(root, assets, target.rsplit("/", 1)[-1], name, parents)
    raw = _encode(name, sample, drivers)
    frames, duration = sample["length"], sample["duration"]
    rate = (frames - 1) / duration
    # SRC: lib/model/model.cpp::loadAnimations appends ".animation".
    # lib/model/model_action.cpp registers a filler for continuous playback.
    field = ("name", 1, name.encode("ascii"))
    model["children"].extend([
        ("animation", 0, dict(own=b"", type=1, children=[
            field, ("nodes", 1, nodes.encode("ascii")), ("frameRate", 3, struct.pack("<f", rate))])),
        ("action", 0, dict(own=b"", type=1, children=[
            field, ("animation", 1, name.encode("ascii")), ("filler", 4, b"\x01")]))
    ])
    channels = sample["channels"]
    info = dict(source=sample["source"], skeleton=sample["skeleton"], name=name,
                target=nodes + ".animation", duration=duration, frames=frames, frame_rate=rate,
                source_tracks=sample["sourceTracks"], animated=sum("track" in c for c in channels),
                reference=sum("track" not in c for c in channels), drivers=len(drivers))
    return info, raw
