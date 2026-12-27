"""Read the legacy X9 terrain sections. Never synthesize render or collision data."""
from collections import Counter
from dataclasses import dataclass
import math
from struct import Struct, unpack_from


# SRC: BigWorld-Engine-2.0.1/src/lib/terrain/terrain_data.hpp:113-123 and
# terrain1/common_terrain_block1.hpp:110-120. A legacy header occupies 64 words.
_HEADER = Struct('<IIIfIIII224x')


@dataclass(frozen=True)
class LegacyTerrain:
    version: int
    width: int
    height: int
    spacing: float
    textures: tuple
    detail_size: tuple
    heights: tuple
    blends: bytes
    shadows: bytes
    holes: bytes
    detail: bytes

    @property
    def cells(self):
        # SRC: terrain1/common_terrain_block1.cpp:119-131. A single row/column
        # of neighbouring poles is stored beyond each visible edge.
        return self.width - 3, self.height - 3

    def pole(self, x, z):
        """Read an exact visible sample. x and z are grid indices, not metres."""
        # SRC: terrain1/terrain_height_map1.cpp:332-344,381.
        w, h = self.cells
        if not 0 <= x <= w or not 0 <= z <= h:
            raise IndexError('Terrain sample outside visible grid')
        return self.heights[(z + 1) * self.width + x + 1]

    def is_hole(self, x, z):
        w, h = self.cells
        if not 0 <= x < w or not 0 <= z < h:
            raise IndexError('Terrain cell outside visible grid')
        return bool(self.holes[z * w + x])

    def summary(self):
        return dict(version=self.version, width=self.width, height=self.height,
                    spacing=self.spacing, cells=list(self.cells),
                    size_m=[n * self.spacing for n in self.cells],
                    textures=list(self.textures), detail_size=list(self.detail_size),
                    height_samples=len(self.heights), height_min=min(self.heights),
                    height_max=max(self.heights), hole_count=self.holes.count(1),
                    blend_bytes=len(self.blends), shadow_bytes=len(self.shadows),
                    detail_bytes=len(self.detail))


def parse_terrain(section: bytes) -> LegacyTerrain:
    """Read a .cdata/terrain payload from native_resources.primitive_chunks."""
    if not isinstance(section, bytes):
        raise TypeError('Expected a binary terrain section')
    if len(section) < _HEADER.size:
        raise ValueError('Truncated terrain header')
    version, w, h, step, layers, slot, dw, dh = _HEADER.unpack_from(section)
    # These are on-disk X9 revisions observed in the supplied practice BAG.
    # They differ from OSE's 100/200 space-level renderer versions.
    if version not in (0x101, 0x10000):
        raise ValueError('Unknown legacy terrain revision %#x' % version)
    if w < 4 or h < 4 or not math.isfinite(step) or step <= 0:
        raise ValueError('Invalid terrain grid or sample spacing')
    if layers != 4 or not slot or not dw or not dh:
        raise ValueError('Invalid legacy terrain layer table')
    # SRC: terrain1/common_terrain_block1.cpp:375-433 and
    # terrain1/terrain_hole_map1.cpp:195. The final dw*dh bytes are
    # retained verbatim. Their material interpretation is X9-specific.
    count = w * h
    heights = _HEADER.size + layers * slot
    blends = heights + count * 4
    shadows = blends + count * 4
    holes = shadows + count * 2
    detail = holes + (w - 3) * (h - 3)
    if detail + dw * dh != len(section):
        raise ValueError('Terrain lengths do not match header dimensions')
    samples = unpack_from('<%df' % count, section, heights)
    if not all(map(math.isfinite, samples)):
        raise ValueError('Non-finite terrain height')
    if any(value > 1 for value in section[holes:detail]):
        raise ValueError('Invalid terrain hole flag')
    names = tuple(section[i:i + slot].split(b'\0', 1)[0].decode('ascii', 'surrogateescape')
                  for i in range(_HEADER.size, heights, slot))
    return LegacyTerrain(version, w, h, step, names, (dw, dh), samples,
                         section[blends:shadows], section[shadows:holes],
                         section[holes:detail], section[detail:])


def _collision_sources(assets, models):
    """Inventory possible model collision sources. Do not assert a usable BSP tree."""
    from ..scene.mesh import bin_sections

    def optional(path):
        try:
            return assets.get(path)
        except KeyError:
            return None

    # SRC: lib/moo/visual_common.hpp:195-280. Keep the resource search order.
    sources, placements, tokens = Counter(), Counter(), Counter()
    missing = []
    for name, count in models.items():
        model = assets.packed.read(assets.get(name))
        visual = (assets.packed.text(model, 'nodefullVisual') or
                  assets.packed.text(model, 'nodelessVisual'))
        payload = None
        if optional(visual + '_bsp.visual') is not None:
            source = '_bsp.visual'
        else:
            parts = bin_sections(assets.get(visual + '.primitives'))
            if 'bsp2' in parts:
                source, payload = 'bsp2', parts['bsp2']
            elif 'bsp' in parts:
                source, payload = 'bsp', parts['bsp']
            else:
                payload = optional(visual + '.bsp')
                source = '.bsp' if payload is not None else 'none'
        if source == 'none':
            missing.append(name)
        elif payload is not None:
            # SRC: lib/physics2/bsp.cpp:1023-1029,1337-1374.
            key = {b'BSP\0': 'legacy', b'BSP\2': 'current'}.get(payload[:4], 'unknown')
            tokens[key] += 1
        sources[source] += 1
        placements[source] += count
    return dict(unique_models=dict(sources), placements=dict(placements),
                binary_headers=dict(tokens), no_bsp_source=sorted(missing))


def inspect_practice(assets, *, scan_models=False):
    """Validate the supplied model-only practice space. Read every declared block."""
    from ..scene import PRACTICE
    from ..scene.mesh import bin_sections
    from ..resource_audit import xml

    # SRC: lib/chunk/chunk_format.hpp and universes/eg/zd_gangtyztest/space.settings.
    prefix = PRACTICE + '/'
    settings = assets.get(prefix + 'space.settings')
    root = xml(settings)
    if root.tag != 'root' or root.find('terrain') is not None:
        raise ValueError('Expected original X9 space.settings without terrain metadata')
    bounds = tuple(int(root.findtext('bounds/' + k, '')) for k in ('minX', 'maxX', 'minY', 'maxY'))
    if bounds != (-2, 1, -2, 1) or int(root.findtext('totalChunk', '')) != 16:
        raise ValueError('Unexpected practice space bounds or chunk count')
    min_x, max_x, min_z, max_z = bounds
    revisions = Counter()
    textures = Counter()
    models = Counter()
    samples = nonzero = holes = linked = 0
    for x in range(min_x, max_x + 1):
        for z in range(min_z, max_z + 1):
            key = prefix + '%04x%04xo' % (x & 0xffff, z & 0xffff)
            chunk = assets.packed.read(assets.get(key + '.chunk'))
            tags = Counter(name for name, _, _ in chunk['children'])
            # SRC: lib/chunk/chunk_terrain.cpp:613-624,1138-1163,1275.
            # A linked block requires a renderer and obstacle implementation.
            linked += tags['terrain'] + tags['terrain2']
            if linked:
                raise ValueError('Active terrain reference in ' + key)
            # SRC: lib/chunk/chunk.cpp:588-599. Included files may add terrain.
            if tags['include']:
                raise ValueError('Unverified chunk include in ' + key)
            models.update(assets.packed.text(node, 'resource')
                          for node in assets.packed.children(chunk, 'model'))
            parts = bin_sections(assets.get(key + '.cdata'))
            if 'terrain2' in parts or 'terrain' not in parts:
                raise ValueError('Unexpected terrain sections in ' + key)
            block = parse_terrain(parts['terrain'])
            nonzero += sum(map(bool, block.heights))
            holes += block.holes.count(1)
            if (block.cells != (50, 50) or block.spacing != 2.0 or
                    block.detail_size != (53, 53) or nonzero or holes or any(block.detail) or
                    any(name not in ('', 'system/maps/notfound.dds') for name in block.textures)):
                raise ValueError('Unexpected legacy terrain contents in ' + key)
            revisions[hex(block.version)] += 1
            textures.update(block.textures)
            samples += len(block.heights)
    if not models or not all(models):
        raise ValueError('Missing model placements or resources in practice scene')
    report = dict(space=PRACTICE, bounds=list(bounds), chunks=sum(revisions.values()),
                  revisions=dict(revisions), model_placements=sum(models.values()),
                  textures=dict(textures), height_samples=samples,
                  nonzero_heights=nonzero, hole_count=holes, chunk_terrain_tags=linked)
    if scan_models:
        report['collision_sources'] = _collision_sources(assets, models)
    return settings, report


def practice_settings(assets, ose_defaults: bytes) -> bytes:
    """Return a byte-preserving space.settings overlay for this verified space.

    No file is opened for writing. Only version metadata is inserted. A caller
    can mount the result in the generated project's resource tree.
    """
    from ..resource_audit import xml

    # SRC: lib/terrain/manager.cpp:63,105 and terrain_settings.cpp:110-111,
    # 168-225,270-281. Missing settings imply v100 and later get dereferenced.
    # v200 reads each missing map size from the installed OSE defaults.
    defaults = xml(ose_defaults)
    version = int(defaults.findtext('version', ''))
    if version != 200:
        raise ValueError('Expected OSE Terrain2 defaults')
    for field in ('lodMapSize', 'aoMapSize', 'heightMapSize', 'normalMapSize',
                  'holeMapSize', 'shadowMapSize', 'blendMapSize'):
        size = int(defaults.findtext(field, ''))
        if size <= 0 or (field == 'heightMapSize' and size & (size - 1)):
            raise ValueError('Invalid OSE terrain setting: ' + field)
    settings, _ = inspect_practice(assets)
    end = b'</root>'
    if not settings.rstrip().endswith(end) or settings.count(end) != 1:
        raise ValueError('Unsupported XML structure for space.settings')
    marker = b'\t<terrain><version>%d</version></terrain>\r\n' % version
    return settings.replace(end, marker + end)
