# -*- coding: utf-8 -*-
"""Geometric decisions for the second pipe of a single serpentine."""
from __future__ import division

from serpentine_frame import inlet_frame
from serpentine_validation import validate_route, _continuation_distance

from build_progress import checkpoint

from floor_heating_geometry import (TOLERANCE, _correct_entry, _distance, _inside,
                                    _offset_polygon, _on_segment)
from floor_heating_pair import _entry_at_depth
from vector_walk import _valid_join, _segment_inside_contour


def _path_inside(vertices, contour, min_segment_mm):
    return bool(vertices) and _inside(vertices[-1], contour) and all(
        _distance(start, end) >= min_segment_mm - TOLERANCE and
        _segment_inside_contour(start, end, contour)
        for start, end in zip(vertices, vertices[1:]))


def _contour_chain(contour, edge, normal, sweep):
    """Follow actual boundary edges on the return side, including shoulders."""
    top = max(p[1] * normal[1] for p in contour)
    candidates = []
    for i, a in enumerate(contour):
        b = contour[(i + 1) % len(contour)]
        if not _on_segment(edge, a, b):
            continue
        for step, index in ((1, (i + 1) % len(contour)), (-1, i)):
            path = [edge]
            for unused in range(len(contour) + 1):
                point = contour[index]
                if (point[1] - path[-1][1]) * normal[1] < -TOLERANCE:
                    break
                if _distance(point, path[-1]) > TOLERANCE:
                    path.append(point)
                if point[1] * normal[1] >= top - TOLERANCE:
                    break
                index = (index + step) % len(contour)
            if len(path) > 1:
                delta = (path[1][1] - edge[1]) * normal[1]
                outward = -(path[1][0] - edge[0]) * sweep[0]
                candidates.append(((delta > TOLERANCE, outward,
                                    path[-1][1] * normal[1]), path))
    if not candidates:
        raise ValueError("serpentine_contour_has_no_forward_path")
    return max(candidates, key=lambda item: item[0])[1]


def _boundary_paths(contour, start, target):
    """The two perimeter walks to an endpoint on a boundary edge."""
    ring = []
    for i, a in enumerate(contour):
        b = contour[(i + 1) % len(contour)]
        points = [a] + [p for p in (start, target)
                        if _on_segment(p, a, b) and
                        _distance(p, a) > TOLERANCE and
                        _distance(p, b) > TOLERANCE]
        for point in sorted(points, key=lambda p: _distance(a, p)):
            if not ring or _distance(point, ring[-1]) > TOLERANCE:
                ring.append(point)
    begin = next((i for i, p in enumerate(ring)
                  if _distance(p, start) <= TOLERANCE), None)
    end = next((i for i, p in enumerate(ring)
                if _distance(p, target) <= TOLERANCE), None)
    if begin is None or end is None:
        return []
    paths = []
    for step in (1, -1):
        path = [ring[begin]]
        i = begin
        while i != end:
            i = (i + step) % len(ring)
            path.append(ring[i])
        paths.append(path)
    return paths


def _subtract(spans, low, high):
    result = []
    for a, b in spans:
        if high <= a + TOLERANCE or low >= b - TOLERANCE:
            result.append((a, b))
        else:
            if a - TOLERANCE <= low <= b + TOLERANCE:
                result.append((a, max(a, min(b, low))))
            if a - TOLERANCE <= high <= b + TOLERANCE:
                result.append((min(b, max(a, high)), b))
    return result


def _lane_spans(y, contour, boundary, spacing):
    xs = sorted(set(p[0] for p in contour))
    spans = []
    for a, b in zip(xs, xs[1:]):
        if _inside(((a + b) / 2.0, y), contour):
            if spans and abs(spans[-1][1] - a) <= TOLERANCE:
                spans[-1] = (spans[-1][0], b)
            else:
                spans.append((a, b))
    # No endpoint caps around shoulders: preserving a straight lane is
    # preferable to introducing a short jog just to keep nominal pitch.
    # The join validator still rejects every crossing or overlap.
    for a, b in zip(boundary, boundary[1:]):
        if min(a[1], b[1]) - TOLERANCE <= y <= max(a[1], b[1]) + TOLERANCE:
            spans = _subtract(spans, min(a[0], b[0]) - spacing,
                              max(a[0], b[0]) + spacing)
    return spans


def _intersect(first, second):
    return [(max(a, c), min(b, d)) for a, b in first for c, d in second
            if max(a, c) <= min(b, d) + TOLERANCE]


def _contour_prefix(chain, y, normal):
    path = [chain[0]]
    for a, b in zip(chain, chain[1:]):
        if (abs(a[0] - b[0]) <= TOLERANCE and
                min(a[1], b[1]) - TOLERANCE <= y <=
                max(a[1], b[1]) + TOLERANCE):
            target = (a[0], y)
            if _distance(path[-1], target) > TOLERANCE:
                path.append(target)
            if len(path) > 1 and abs(path[-1][0] - path[-2][0]) <= TOLERANCE:
                return path
        path.append(b)
    return None


def _first_pipe(polygon, contour, start, normal, sweep, spacing,
                offset, boundary, max_turns, min_segment):
    raw = _entry_at_depth(polygon, start, normal, offset)
    entry = _correct_entry(raw, normal, contour, spacing)
    if not _inside(entry, contour):
        raise ValueError("serpentine_entry_outside_contour")
    vertices = [start]
    lateral = (entry[0], start[1])
    for p in (lateral, entry):
        if _distance(vertices[-1], p) > TOLERANCE:
            vertices.append(p)
    direction = sweep
    for unused in range(max_turns + 2):
        checkpoint()
        point = vertices[-1]
        spans = _lane_spans(point[1], contour, boundary, spacing)
        span = next((s for s in spans if s[0] - TOLERANCE <= point[0] <=
                     s[1] + TOLERANCE), None)
        if span is None:
            break
        next_y = point[1] + normal[1] * spacing
        # Check every interval of the prospective connector, not just its
        # endpoints: a shoulder can lie between two lane levels.
        levels = sorted(set([point[1], next_y] +
                            [p[1] + d for p in boundary + contour
                             for d in (-spacing, 0, spacing)
                             if min(point[1], next_y) < p[1] + d <
                             max(point[1], next_y)]))
        feasible = [span]
        for y in levels + [(a + b) / 2.0 for a, b in zip(levels, levels[1:])]:
            feasible = _intersect(feasible, _lane_spans(y, contour, boundary, spacing))
        reachable = [(max(a, point[0]), b) if direction[0] > 0 else
                     (a, min(b, point[0])) for a, b in feasible]
        reachable = [(a, b) for a, b in reachable if a <= b + TOLERANCE]
        can_turn = bool(reachable)
        if can_turn:
            x = (max(b for a, b in reachable) if direction[0] > 0 else
                 min(a for a, b in reachable))
        else:
            x = span[1] if direction[0] > 0 else span[0]
        travel = abs(x - point[0])
        if travel > min_segment + TOLERANCE:
            vertices.append((x, point[1]))
        elif len(vertices) > 2:
            break
        elif any(a - TOLERANCE <= point[0] <= b + TOLERANCE
                 for a, b in feasible):
            x = point[0]
        else:
            break
        if not can_turn:
            break
        vertices.append((x, next_y))
        direction = (-direction[0], 0.0)
    return vertices, entry


@inlet_frame
def build_single_serpentine_route(polygon, right_start, left_start,
                                  entry_direction, max_turns,
                                  left_to_right=True, offset_mm=200.0,
                                  spacing_mm=150.0, min_segment_mm=1.0,
                                  max_length_mm=None):
    """Find a contour approach for pipe two and join it to a snake prefix."""
    if isinstance(max_turns, bool) or int(max_turns) != max_turns or max_turns < 0:
        raise ValueError("max_turns_must_be_nonnegative_integer")
    if offset_mm < 0 or spacing_mm <= 0 or min_segment_mm < 0:
        raise ValueError("invalid_geometry_parameters")
    entry_direction = tuple(map(float, entry_direction))
    if entry_direction not in ((0.0, 1.0), (0.0, -1.0)):
        raise ValueError("serpentine_requires_vertical_entry")
    polygon = [tuple(map(float, p)) for p in polygon]
    right_start, left_start = tuple(right_start), tuple(left_start)
    sweep = 1.0 if left_to_right else -1.0
    first_side = ("right" if (right_start[0] - left_start[0]) * sweep > 0
                  else "left")
    second_side = "left" if first_side == "right" else "right"
    first_start = right_start if first_side == "right" else left_start
    second_start = left_start if first_side == "right" else right_start
    contour = _offset_polygon(polygon, offset_mm)
    # Both feeds turn at the same boundary offset. The next return lane
    # is one pitch deeper and clears the contour approach naturally.
    raw_entry = _entry_at_depth(polygon, second_start,
                                entry_direction, offset_mm)
    second_entry = _correct_entry(raw_entry, entry_direction, contour,
                                  spacing_mm)
    if not _inside(second_entry, contour):
        raise ValueError(u"Вторая труба не может выйти на свой отступ")
    outward = (-sweep, 0.0)
    edge_x = second_entry[0] - sweep * _continuation_distance(
        second_entry, outward, contour)
    boundary_x = edge_x
    if abs(edge_x - second_entry[0]) <= min_segment_mm + TOLERANCE:
        # A sub-tolerance lateral cannot be built. Keep this contour leg at
        # the inlet X and reserve its actual position in the sweep instead.
        edge_x = second_entry[0]
    entry_path = [second_start]
    lateral = (second_entry[0], second_start[1])
    if _distance(entry_path[-1], lateral) > TOLERANCE:
        entry_path.append(lateral)
    if _distance(entry_path[-1], second_entry) > TOLERANCE:
        entry_path.append(second_entry)
    chain = _contour_chain(contour, (boundary_x, second_entry[1]),
                           entry_direction, (sweep, 0.0))
    if abs(edge_x - boundary_x) > TOLERANCE:
        chain = [(edge_x if abs(p[0] - boundary_x) <= TOLERANCE else p[0], p[1])
                 for p in chain]
    boundary = [second_entry] + chain
    first_vertices, first_entry = _first_pipe(
        polygon, contour, first_start, entry_direction, (sweep, 0.0),
        spacing_mm, offset_mm, boundary, max_turns, min_segment_mm)
    length_limited = False
    full_length = None
    # Candidate joins are tried from the longest complete first-pipe prefix.
    for length in range(len(first_vertices), 1, -1):
        checkpoint()
        first = first_vertices[:length]
        if (len(first) < 3 or
                abs(first[-1][1] - first[-2][1]) > TOLERANCE):
            continue
        returning = (first[-1][0] - first[-2][0]) * sweep < -TOLERANCE
        if returning:
            contour_prefix = _contour_prefix(chain, first[-1][1], entry_direction)
            if contour_prefix is None:
                continue
            first[-1] = contour_prefix[-1]
            prefixes = [contour_prefix]
        else:
            direction = (sweep, 0.0)
            travel = _continuation_distance(first[-2], direction, contour)
            first[-1] = (first[-2][0] + sweep * travel, first[-1][1])
            prefixes = [path for path in _boundary_paths(contour, chain[0], first[-1])
                        if len(path) > 1 and
                        _on_segment(chain[1], path[0], path[1])]
        if not _path_inside(first[1:], contour, min_segment_mm):
            continue
        target = first[-1]
        if (target[1] - second_entry[1]) * entry_direction[1] <= min_segment_mm:
            continue
        candidates = [entry_path + prefix for prefix in prefixes
                      if len(prefix) > 1 and
                      abs(prefix[-1][0] - prefix[-2][0]) <= TOLERANCE]
        for path in candidates:
            second = [path[0]]
            for point in path[1:]:
                if _distance(second[-1], point) > TOLERANCE:
                    second.append(point)
            if len(second) < 2 or second[-1] != target:
                continue
            inside_part = second[second.index(second_entry):]
            if not _path_inside(inside_part, contour, min_segment_mm):
                continue
            right = first if first_side == "right" else second
            left = second if first_side == "right" else first
            valid, reason = _valid_join(right, left, None, contour,
                                        spacing_mm, min_segment_mm, allow_contour_compression=True)
            if not valid:
                continue
            turns = {}
            branches = {}
            for side, vertices in ((first_side, first),
                                   (second_side, second)):
                count = sum(1 for a, b, c in zip(vertices, vertices[1:],
                                                vertices[2:])
                            if abs((b[0] - a[0]) * (c[1] - b[1]) -
                                   (b[1] - a[1]) * (c[0] - b[0])) > TOLERANCE)
                turns[side] = count
                branches[side] = {"vertices": vertices,
                                  "turns_used": count,
                                  "stop_reason": "connected"}
            if max(turns.values()) > max_turns:
                continue
            result = {"branches": branches, "contour": contour,
                      "turns_by_branch": turns,
                      "turns_used": sum(turns.values()),
                      "stop_reason": {"right": "connected", "left": "connected"},
                      "join": {"connected": True,
                               "method": "contour_approach", "bridge": None},
                      "rollback": None, "abandoned_segments": [],
                      "validated": False, "allow_contour_compression": True,
                      "journal": [{
                          "step": 1, "action": "single_serpentine_input",
                          "polygon": [list(p) for p in polygon],
                          "right_start": list(right_start),
                          "left_start": list(left_start),
                          "entry_direction": list(entry_direction),
                          "left_to_right": bool(left_to_right),
                          "first_branch": first_side, "second_branch": second_side,
                          "offset_mm": offset_mm,
                          "spacing_mm": spacing_mm, "min_segment_mm": min_segment_mm,
                          "max_turns": max_turns, "max_length_mm": max_length_mm}]}
            result["journal"].append({"step": 2,
                                      "action": "single_serpentine_join",
                                      "first_branch": first_side,
                                      "second_branch": second_side,
                                      "first_entry": list(first_entry),
                                      "second_entry": list(second_entry),
                                      "second_approach": "boundary_chain",
                                      "second_path": [list(p) for p in second]})
            try:
                length = validate_route(result, min_segment_mm, max_turns)
            except ValueError:
                continue
            if max_length_mm is not None and length > max_length_mm + TOLERANCE:
                length_limited = True
                full_length = max(full_length or 0.0, length)
                continue
            result['length_limit_mm'] = max_length_mm
            result['length_limit_hit'] = length_limited
            if length_limited:
                result['full_length_mm'] = full_length
                result['journal'].append({'step': len(result['journal']) + 1,
                                          'action': 'closed_length_limit',
                                          'limit_mm': max_length_mm, 'length_mm': length})
            return result
    if length_limited:
        raise ValueError('serpentine_no_closed_route_within_length_limit')
    raise ValueError(u"Змейку построить нельзя: нет свободного хода второй трубы")
