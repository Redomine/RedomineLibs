# -*- coding: utf-8 -*-
"""Input and output invariants shared by both serpentine builders."""
import math

from build_progress import checkpoint
from floor_heating_geometry import TOLERANCE, _distance, _offset_polygon, _inside


def segment_distance(a, b, c, d):
    """Exact distance for axis-aligned segments, including intersections."""
    dx = max(min(a[0], b[0]) - max(c[0], d[0]),
             min(c[0], d[0]) - max(a[0], b[0]), 0.0)
    dy = max(min(a[1], b[1]) - max(c[1], d[1]),
             min(c[1], d[1]) - max(a[1], b[1]), 0.0)
    return math.hypot(dx, dy)


def check_path(vertices, closed=False):
    if len(vertices) < (4 if closed else 2):
        raise ValueError('serpentine_missing_segments')
    segments = list(zip(vertices, vertices[1:] + vertices[:1] if closed else vertices[1:]))
    for i, (a, b) in enumerate(segments):
        checkpoint()
        if _distance(a, b) <= TOLERANCE:
            raise ValueError('serpentine_zero_segment')
        if abs(a[0] - b[0]) > TOLERANCE and abs(a[1] - b[1]) > TOLERANCE:
            raise ValueError('serpentine_nonorthogonal_segment')
        for j in range(i + 1, len(segments)):
            c, d = segments[j]
            adjacent = j == i + 1 or (closed and i == 0 and j == len(segments) - 1)
            if adjacent:
                axis_a = 1 if abs(b[0] - a[0]) <= TOLERANCE else 0
                axis_b = 1 if abs(d[0] - c[0]) <= TOLERANCE else 0
                if axis_a == axis_b and (b[axis_a] - a[axis_a]) * (d[axis_a] - c[axis_a]) < 0:
                    raise ValueError('serpentine_backtrack')
            elif segment_distance(a, b, c, d) <= TOLERANCE:
                raise ValueError('serpentine_self_intersection')


def turn_count(vertices):
    axes = [1 if abs(b[0] - a[0]) <= TOLERANCE else 0
            for a, b in zip(vertices, vertices[1:])]
    return sum(a != b for a, b in zip(axes, axes[1:]))


def validate_request(request):
    def number(value):
        value = float(value)
        if math.isnan(value) or math.isinf(value):
            raise ValueError('serpentine_nonfinite_parameter')
        return value

    for key in ('offset_mm', 'spacing_mm', 'min_segment_mm', 'max_turns', 'max_rounds', 'max_length_mm'):
        if key not in request or request[key] is None:
            continue
        value = number(request[key])
        if key in ('max_turns', 'max_rounds'):
            if isinstance(request[key], bool) or int(value) != value:
                raise ValueError('serpentine_limit_must_be_integer')
            request[key] = int(value)
        else:
            request[key] = value
        if value < 0 or (key in ('spacing_mm', 'max_rounds', 'max_length_mm') and value == 0):
            raise ValueError('serpentine_invalid_geometry_parameters')
    if request['spacing_mm'] <= max(TOLERANCE, request['min_segment_mm']):
        raise ValueError('serpentine_spacing_too_short')
    if TOLERANCE < request['offset_mm'] < request['min_segment_mm'] - TOLERANCE:
        raise ValueError('serpentine_entry_offset_too_short')
    for key in ('right_start', 'left_start', 'entry_direction'):
        request[key] = tuple(number(v) for v in request[key])
        if len(request[key]) != 2:
            raise ValueError('serpentine_requires_2d_points')
    polygon = [tuple(number(v) for v in p) for p in request['polygon']]
    if any(len(p) != 2 for p in polygon):
        raise ValueError('serpentine_requires_2d_points')
    if len(polygon) > 1 and _distance(polygon[0], polygon[-1]) <= TOLERANCE:
        polygon.pop()
    check_path(polygon, True)
    request['polygon'] = polygon
    contour = _offset_polygon(polygon, request['offset_mm'])
    check_path(contour, True)
    # Every inset edge must retain its direction. A collapsed neck or room
    # can otherwise turn inside out while still looking like a valid polygon.
    from vector_walk import _segment_inside_contour
    for i, (a, b) in enumerate(zip(contour, contour[1:] + contour[:1])):
        c, d = polygon[i], polygon[(i + 1) % len(polygon)]
        if ((b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1]) <= 0 or
                not _segment_inside_contour(a, b, polygon)):
            raise ValueError('serpentine_offset_collapses_region')
        if any(segment_distance(a, b, c, d) < request['offset_mm'] - TOLERANCE
               for c, d in zip(polygon, polygon[1:] + polygon[:1])):
            raise ValueError('serpentine_offset_collapses_region')


def validate_route(route, minimum=0.0, max_turns=None, max_length=None):
    from vector_walk import _segment_inside_contour
    if not route['join'].get('connected'):
        raise ValueError('serpentine_route_not_connected')
    right = list(map(tuple, route['branches']['right']['vertices']))
    left = list(map(tuple, route['branches']['left']['vertices']))
    if len(right) < 2 or len(left) < 2:
        raise ValueError('serpentine_missing_segments')
    bridge = route['join'].get('bridge')
    if bridge:
        bridge = list(map(tuple, bridge))
        if len(bridge) != 2:
            raise ValueError('serpentine_invalid_bridge')
        if _distance(right[-1], bridge[1]) <= TOLERANCE:
            bridge.reverse()
        if _distance(right[-1], bridge[0]) > TOLERANCE or _distance(left[-1], bridge[1]) > TOLERANCE:
            raise ValueError('serpentine_detached_bridge')
        if not _segment_inside_contour(bridge[0], bridge[1], route['contour']):
            raise ValueError('serpentine_bridge_outside')
        chain = right + list(reversed(left))
    else:
        if _distance(right[-1], left[-1]) > TOLERANCE:
            raise ValueError('serpentine_disconnected_tips')
        chain = right + list(reversed(left[:-1]))
    check_path(chain)
    length = sum(_distance(a, b) for a, b in zip(chain, chain[1:]))
    if any(_distance(a, b) < minimum - TOLERANCE for a, b in zip(chain, chain[1:])):
        raise ValueError('serpentine_short_segment')
    turns = {}
    for side, vertices in (('right', right), ('left', left)):
        if not all(_segment_inside_contour(a, b, route['contour'])
                   for a, b in zip(vertices[1:], vertices[2:])):
            raise ValueError('serpentine_segment_outside_contour')
        turns[side] = turn_count(vertices + [bridge[1] if side == 'right' else bridge[0]]
                                 if bridge else vertices)
        if max_turns is not None and turns[side] > max_turns:
            raise ValueError('serpentine_turn_limit_exceeded')
    if max_length is not None and length > max_length + TOLERANCE:
        raise ValueError('serpentine_length_limit_exceeded')
    for side in turns:
        route['branches'][side]['turns_used'] = turns[side]
    route['turns_by_branch'] = turns
    route['turns_used'] = sum(turns.values())
    route['length_mm'] = length
    route['validated'] = True
    return length


def _continuation_distance(origin, direction, contour):
    """First exterior interval, rather than the first tangent boundary hit."""
    axis = 0 if direction[0] else 1
    sign = direction[axis]
    cuts = sorted(set([0.0] + [max(0.0, (p[axis] - origin[axis]) / sign)
                              for p in contour]))
    for low, high in zip(cuts, cuts[1:]):
        sample = (origin[0] + direction[0] * (low + high) / 2.0,
                  origin[1] + direction[1] * (low + high) / 2.0)
        if not _inside(sample, contour):
            return low
    return cuts[-1]

