"""Filter only unsupported X9 particle layers in the isolated scene overlay."""
from .audit import _texture
from .mesh import require
from .packed import assign_string


def adapt_particles(assets, path):
    """Return the filtered PackedSection tree and layer-by-layer evidence."""
    p = assets.packed
    root = p.read(assets.get(path))
    preserved, accepted, skipped = [], [], []
    textures = {}
    for entry in root["children"]:
        name, kind, section = entry
        # SRC: meta_particle_system.cpp::load tests serialiseVersionData in
        # each system or its first child. Preserve option/extendInfo metadata.
        inner = section
        if kind == 0 and not p.children(section, "serialiseVersionData"):
            first = section["children"][:1]
            if first and first[0][1] == 0:
                inner = first[0][2]
        if kind != 0 or not p.children(inner, "serialiseVersionData"):
            preserved.append(entry)
            continue
        renderers = [(key, value) for block in p.children(inner, "Renderer")
                     if isinstance(block, dict) for key, _, value in block["children"]]
        require(len(renderers) == 1, "Ambiguous X9 particle renderer " + path + "/" + name)
        renderer, settings = renderers[0]
        mode = int(p.text(settings, "materialFX_") or 0)
        record = dict(system=name, renderer=renderer, mode=mode)
        # SRC: lib/particle/particle_system.cpp:332-346 calls the OSE factory
        # with the exact child name. ModelEffect has no corresponding factory.
        if renderer not in ("SpriteParticleRenderer", "TrailParticleRenderer"):
            skipped.append(dict(record, reason="no OSE renderer", model=p.text(settings, "model")))
            continue
        source = p.text(settings, "textureName_")
        if source:
            _texture(assets, textures, source)
        record.update(source_texture=source, texture=textures.get(source))
        # SRC: sprite_particle_renderer.hpp::MaterialFX ends with FX_MAX=8.
        if renderer == "SpriteParticleRenderer" and not 0 <= mode < 8:
            skipped.append(dict(record, reason="unsupported Sprite MaterialFX"))
            continue
        if not record["texture"]:
            skipped.append(dict(record, reason="missing particle texture"))
            continue
        assign_string(settings, "textureName_", record["texture"])
        accepted.append(record)
        preserved.append(entry)
    root["children"] = preserved
    return root, dict(accepted=accepted, skipped=skipped, instances=[], target=None)
