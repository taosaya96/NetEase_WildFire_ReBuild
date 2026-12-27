"""Static X9 Detour navigation, read directly from OSE ResMgr.

Use the mesh's own polygon references, detailed triangles and directed links.
The generated corridor uses portal midpoints. It is not a claim of parity
with the proprietary X9 path smoothing or dynamic obstacle backend.
"""
from __future__ import absolute_import
from heapq import heappush, heappop
from math import sqrt
from struct import Struct


_spaces = {}
_names = {}
_errors = {}


class NavigationUnavailable(Exception):
    pass


# SRC: OSE third_party/recastnavigation/Detour/Include/DetourNavMesh.h
# dtMeshHeader, dtPoly, dtLink, dtPolyDetail. Shipped .nav files use
# 32-bit polygon refs, six vertices per polygon and little-endian v7 tiles.
_SET = Struct('<4sII5fII')
_TILE = Struct('<II')
_HEADER = Struct('<4s14i10f')
_POLY = Struct('<I6H6HHBB')
_LINK = Struct('<IIBBBB')
_VEC = Struct('<3f')
_DETAIL = Struct('<IIBBxx')
_TRI = Struct('<BBBB')
_END = 0xffffffff


def _require(ok, message):
    if not ok:
        raise NavigationUnavailable(message)


def _distance(a, b):
    return sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _point(pos):
    values = tuple(float(pos[i]) for i in range(3))
    _require(all(-float('inf') < x < float('inf') for x in values), 'Non-finite position')
    return values


class _Polygon(object):
    __slots__ = ('ref', 'tile', 'vertices', 'detail', 'center', 'bounds', 'links', 'ground')

    def __init__(self, ref, tile, vertices, detail, ground):
        self.ref, self.tile = ref, tile
        self.vertices, self.detail = vertices, detail
        self.center = tuple(sum(axis) / len(vertices) for axis in zip(*vertices))
        xs, ys, zs = zip(*vertices)
        self.bounds = min(xs), min(zs), max(xs), max(zs)
        self.links = []
        self.ground = ground

    def height(self, x, z):
        x0, z0, x1, z1 = self.bounds
        if not (x0 <= x <= x1 and z0 <= z <= z1):
            return None
        # Barycentric height from the original detail mesh, not a flattened
        # projection. Reject positions outside all of its triangles.
        for a, b, c in self.detail:
            ux, uz = b[0] - a[0], b[2] - a[2]
            vx, vz = c[0] - a[0], c[2] - a[2]
            det = ux * vz - uz * vx
            if not det:
                continue
            px, pz = x - a[0], z - a[2]
            u = (px * vz - pz * vx) / det
            v = (ux * pz - uz * px) / det
            if u >= -1.e-6 and v >= -1.e-6 and u + v <= 1.000001:
                return a[1] + u * (b[1] - a[1]) + v * (c[1] - a[1])
        return None


class _Mesh(object):
    def __init__(self, data):
        _require(len(data) >= _SET.size, 'Truncated navmesh set')
        header = _SET.unpack_from(data)
        _require(header[:2] == (b'TESM', 1), 'Expected static Detour MSET v1')
        self.tile_count = header[2]
        _require(0 < self.tile_count <= header[-2], 'Invalid tile count')
        self.polys = {}
        self.radius = self.height = None
        pos = _SET.size
        for _ in range(self.tile_count):
            _require(pos + _TILE.size <= len(data), 'Truncated tile reference')
            ref, size = _TILE.unpack_from(data, pos)
            pos += _TILE.size
            _require(ref and _HEADER.size <= size <= len(data) - pos, 'Invalid tile size')
            self._tile(data, pos, size, ref)
            pos += size
        _require(pos == len(data) and self.polys, 'Incomplete mesh or unsupported trailer')
        for poly in self.polys.values():
            for ref, point in poly.links:
                _require(ref in self.polys, 'Unknown polygon reference')

    def _tile(self, data, pos, size, tile):
        h = _HEADER.unpack_from(data, pos)
        _require(h[:2] == (b'VAND', 7), 'Expected Detour DNAV v7')
        count, nv, nl, nd, ndv, nt, nbv, off, base = h[6:15]
        _require(min(h[6:15]) >= 0 and nd == count and not off and base == count,
                 'Unsupported polygon or off-mesh connection layout')
        _require(h[15] > 0 and h[16] >= 0, 'Invalid agent size')
        if self.radius is None:
            self.height, self.radius = h[15:17]
        _require((self.height, self.radius) == h[15:17], 'Inconsistent agent dimensions')
        vertices = pos + _HEADER.size
        polys = vertices + _VEC.size * nv
        links = polys + _POLY.size * count
        detail = links + _LINK.size * nl
        extra = detail + _DETAIL.size * nd
        triangles = extra + _VEC.size * ndv
        _require(triangles + _TRI.size * nt + 16 * nbv == pos + size,
                 'Unexpected Detour tile layout')
        for index in range(count):
            row = _POLY.unpack_from(data, polys + index * _POLY.size)
            first, flags, n, area = row[0], row[-3], row[-2], row[-1]
            _require(3 <= n <= 6 and max(row[1:n+1]) < nv, 'Invalid polygon vertices')
            points = [_VEC.unpack_from(data, vertices + i * _VEC.size) for i in row[1:n+1]]
            vi, ti, vc, tc = _DETAIL.unpack_from(data, detail + index * _DETAIL.size)
            _require(vi + vc <= ndv and ti + tc <= nt and tc, 'Invalid detail mesh')
            coords = points + [_VEC.unpack_from(data, extra + i * _VEC.size)
                               for i in range(vi, vi + vc)]
            faces = []
            for tri in range(ti, ti + tc):
                ids = _TRI.unpack_from(data, triangles + tri * _TRI.size)[:3]
                _require(max(ids) < len(coords), 'Invalid detail triangle')
                faces.append(tuple(coords[i] for i in ids))
            ref = tile | index
            _require(ref not in self.polys, 'Duplicate polygon reference')
            # All static ground in zd_gangtyztest is (flags=1, area=1).
            # Do not infer the team permissions of tagged polygons.
            poly = _Polygon(ref, tile, points, faces, flags == 1 and area == 1)
            self.polys[ref] = poly
            seen = set()
            while first != _END:
                _require(first < nl and first not in seen, 'Invalid or cyclic link list')
                seen.add(first)
                dst, first, edge, side, low, high = _LINK.unpack_from(data, links + first * _LINK.size)
                _require(edge < n and low <= high, 'Invalid portal')
                # SRC: DetourNavMeshQuery.cpp::getPortalPoints. Cross-tile
                # links clip the shared edge to [bmin / 255, bmax / 255].
                t = .5 if side == 0xff else (low + high) / 510.
                crossing = _lerp(points[edge], points[(edge + 1) % n], t)
                poly.links.append((dst, crossing))

    def locate(self, point):
        x, y, z = point
        nearest = None
        for poly in self.polys.values():
            if not poly.ground:
                continue
            level = poly.height(x, z)
            if level is None or abs(level - y) > self.height:
                continue
            candidate = (abs(level - y), poly.ref, (x, level, z))
            if nearest is None or candidate < nearest:
                nearest = candidate
        return nearest[1:] if nearest else None

    def route(self, start, end, check=False):
        begin, finish = self.locate(start), self.locate(end)
        if begin is None or finish is None:
            return []
        start_id, source = begin
        goal_id, goal = finish
        # A* over serialized directed links only. Never connect two points
        # just because their x/z distance is short or their tiles touch.
        target = self.polys[goal_id].center
        previous = {}
        best = {start_id: 0.}
        queue = [(0., 0., start_id)]
        while queue:
            _, cost, ref = heappop(queue)
            if cost != best[ref]:
                continue
            if ref == goal_id:
                points = [goal]
                while ref != start_id:
                    dest = self.polys[ref]
                    ref, crossing = previous[ref]
                    origin = self.polys[ref]
                    x, y, z = crossing
                    # Mesh-edge vertices alone can miss height detail. Sample
                    # the actual ground surface at the portal before returning.
                    level = origin.height(x, z)
                    if level is None:
                        level = dest.height(x, z)
                    if level is not None:
                        crossing = (x, level, z)
                    if check:
                        # The X9 flag is passed by get_path_sync_check. For
                        # this subset additionally verify the interior of
                        # every ground segment against its own detail mesh.
                        mid = _lerp(crossing, points[-1], .5)
                        if dest.height(mid[0], mid[2]) is None:
                            return []
                    points.append(crossing)
                if check:
                    mid = _lerp(source, points[-1], .5)
                    if self.polys[start_id].height(mid[0], mid[2]) is None:
                        return []
                points.append(source)
                return list(reversed(points))
            current = self.polys[ref]
            for other, crossing in current.links:
                neighbor = self.polys[other]
                if not neighbor.ground:
                    continue
                new_cost = cost + _distance(current.center, neighbor.center)
                if other in best and best[other] <= new_cost:
                    continue
                previous[other] = (ref, crossing)
                best[other] = new_cost
                heappush(queue, (new_cost + _distance(neighbor.center, target), new_cost, other))
        return []


class _Space(object):
    def __init__(self, name, meshes):
        self.name = name
        self.meshes = sorted(meshes, key=lambda item: item.radius)

    def select(self, radius):
        minimum = 0. if radius is None else float(radius)
        _require(0. <= minimum < float('inf'), 'Invalid body size')
        for mesh in self.meshes:
            if mesh.radius + 1.e-6 >= minimum:
                return mesh
        raise NavigationUnavailable('No static mesh for agent radius %s' % minimum)

    def path(self, start, end, tag, radius, check):
        import Math
        # SRC: common/utils.py::getRecastTag. Only tag zero is documented by
        # client/logic/navigator.py. Both modes require reachable endpoints.
        _require(tag == 0, 'No verified filter for camp tag %r' % tag)
        mesh = self.select(radius)
        return [Math.Vector3(*point) for point in mesh.route(_point(start), _point(end), check)]


def _load(path):
    import ResMgr
    if not path or path.startswith('/') or '\\' in path or ':' in path or '..' in path.split('/'):
        raise NavigationUnavailable('Invalid resource path')
    base = path[:-4] if path.endswith('.nav') else path
    meshes = []
    # SRC: map package <navmeshes> entries use name.nav, name_1.nav, ...
    # Some maps store CTSM tile caches before the static MSET variants.
    for index in range(32):
        filename = base + ('_%d' % index if index else '') + '.nav'
        try:
            section = ResMgr.openSection(filename)
            data = section.asBinary if section is not None else None
        except (IOError, OSError) as exc:
            _errors[filename] = str(exc)
            break
        if not data:
            break
        if data[:4] != b'TESM':
            _errors[filename] = 'Unsupported navigation variant %r' % data[:4]
            continue
        try:
            meshes.append(_Mesh(data))
        except NavigationUnavailable as exc:
            _errors[filename] = str(exc)
    _require(meshes, 'No supported static navigation resource for ' + path)
    return _Space(path, meshes)


def createSpace(path):
    # SRC: client/logic/navigator.py:45-49, 97-105. Missing spaces return -1.
    if path in _names:
        return _names[path]
    try:
        space = _load(path)
    except NavigationUnavailable as exc:
        _errors[path] = str(exc)
        return -1
    number = len(_spaces) + 1
    _spaces[number] = space
    _names[path] = number
    _errors.pop(path, None)
    return number


def errors():
    return dict(_errors)


def verify_practice_space():
    """Optional in-engine probe using the shipped practice mesh only."""
    name = 'universes/eg/zd_gangtyztest/zd_gangtyztest'
    sid = createSpace(name)
    _require(sid != -1, _errors.get(name, name))
    results = []
    for mesh in _spaces[sid].meshes:
        nodes = [p for p in mesh.polys.values() if p.ground]
        start = min(nodes, key=lambda p: (p.center[0] ** 2 + p.center[2] ** 2, p.ref))
        longest = 0
        unreachable = 0
        for node in nodes:
            path = findPathSync(sid, start.center, node.center, 0, mesh.radius, True)
            if not path:
                unreachable += 1
            elif node.tile != start.tile:
                longest = max(longest, len(path))
        _require(longest > 2, 'No cross-tile path found on the practice mesh')
        results.append({'tiles': mesh.tile_count, 'radius': round(mesh.radius, 3),
                        'polygons': len(nodes), 'unreachable': unreachable,
                        'max_cross_tile_points': longest})
    _errors.pop(name, None)
    return results


def findPathSync(nav_id, start, end, tag=0, radius=None, check=False):
    # SRC: client/logic/navigator.py:429-450 and client/guis/minimap.py:407-429.
    # An empty path means failure. The caller decides how to handle it.
    space = _spaces.get(nav_id)
    if space is None:
        return []
    try:
        points = space.path(start, end, tag, radius, check)
    except NavigationUnavailable as exc:
        _errors[space.name] = str(exc)
        return []
    if points:
        _errors.pop(space.name, None)
    else:
        _errors[space.name] = 'No connected ground corridor between the requested points'
    return points


def debugDrawSpace(space, index=0):
    raise NotImplementedError('No navigation mesh debug renderer installed')


def setDebugDrawFlags(flags):
    raise NotImplementedError('No navigation mesh debug renderer installed')


def debugDrawPath(path_id, path):
    raise NotImplementedError('No navigation path debug renderer installed')
