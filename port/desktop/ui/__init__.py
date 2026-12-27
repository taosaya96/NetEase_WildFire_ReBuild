"""Install the X9 command renderer in an editable BigWorld OSE copy."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATCHES = (
    ('#include "moo/renderer.hpp"', '#include "moo/renderer.hpp"\n#include "x9_draw.ipp"'),
    ('    Moo::rc().endScene();', '    X9Draw::draw();\n    Moo::rc().endScene();'),
    ('    Moo::rc().endScene();', '    Moo::rc().endScene();\n    X9Draw::capture();'),
    ('    PyModelRenderer::fini();', '    X9Draw::fini();\n    PyModelRenderer::fini();'),
)


def apply(src):
    """Register _x9draw via OSE's PyModuleMethodLink and draw before endScene."""
    client = Path(src) / "client"
    target = client / "finale_app.cpp"
    original = target.read_bytes()
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    updated = original
    for anchor, replacement in PATCHES:
        before = anchor.encode("ascii") + newline
        after = replacement.encode("ascii").replace(b"\n", newline) + newline
        if after in updated:
            continue
        if updated.count(before) != 1:
            raise ValueError(f"Unexpected OSE layout in {target}: {anchor}")
        updated = updated.replace(before, after)
    for name in ("x9_draw.ipp", "x9_render.hpp", "x9_commands.hpp", "x9_capture.hpp", "x9_preview.hpp"):
        path = client / name
        data = (HERE / name).read_bytes()
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
    if original != updated:
        target.write_bytes(updated)
