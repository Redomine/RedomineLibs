# -*- coding: utf-8 -*-
"""Run the lane builders in an inlet-aligned frame for any cardinal entry."""
from functools import wraps
from inspect import getcallargs
from serpentine_validation import validate_request, validate_route


def inlet_frame(builder):
    @wraps(builder)
    def oriented(polygon, right_start, left_start, entry_direction,
                 *args, **kwargs):
        request = getcallargs(builder, polygon, right_start, left_start,
                              entry_direction, *args, **kwargs)
        validate_request(request)
        polygon = request['polygon']
        right_start, left_start = request['right_start'], request['left_start']
        normal = request['entry_direction']
        def finish(route):
            validate_route(route, request['min_segment_mm'], request['max_turns'],
                           request.get('max_length_mm'))
            return route
        if normal in ((0.0, 1.0), (0.0, -1.0)):
            return finish(builder(**request))
        if normal not in ((1.0, 0.0), (-1.0, 0.0)):
            raise ValueError("serpentine_requires_cardinal_entry")
        tangent = (normal[1], -normal[0])
        origin = tuple(right_start)

        def local(p):
            x, y = p[0] - origin[0], p[1] - origin[1]
            return (x * tangent[0] + y * tangent[1],
                    x * normal[0] + y * normal[1])

        def world(p):
            return (origin[0] + tangent[0] * p[0] + normal[0] * p[1],
                    origin[1] + tangent[1] * p[0] + normal[1] * p[1])

        request.update(polygon=[local(p) for p in polygon],
                       right_start=local(right_start), left_start=local(left_start),
                       entry_direction=(0.0, 1.0))
        route = finish(builder(**request))
        local_journal = route['journal']
        entries = {}
        for event in local_journal:
            if event['action'] == 'entry':
                entries[event['branch']] = event['corrected']
            elif event['action'] == 'single_serpentine_join':
                entries[event['first_branch']] = event['first_entry']
                entries[event['second_branch']] = event['second_entry']
        header = dict(local_journal[0])
        header.update(polygon=[list(p) for p in polygon],
                      right_start=list(right_start), left_start=list(left_start),
                      entry_direction=list(normal))
        route['journal'] = [header]
        for side in ('right', 'left'):
            route['branches'][side]['vertices'] = [
                world(p) for p in route['branches'][side]['vertices']]
            route['journal'].append({'step': len(route['journal']) + 1,
                                     'action': 'entry', 'branch': side,
                                     'corrected': list(world(entries[side]))})
        route['contour'] = [world(p) for p in route['contour']]
        if route['join'].get('bridge'):
            route['join']['bridge'] = [world(p) for p in route['join']['bridge']]
        # Keep the full diagnostic trace with an explicit frame. Downstream
        # entry trimming consumes only the world-coordinate events above.
        route['journal'].append({'step': len(route['journal']) + 1,
                                 'action': 'inlet_frame_trace',
                                 'origin': list(origin),
                                 'tangent': list(tangent), 'normal': list(normal),
                                 'local_journal': local_journal})
        return finish(route)
    return oriented
