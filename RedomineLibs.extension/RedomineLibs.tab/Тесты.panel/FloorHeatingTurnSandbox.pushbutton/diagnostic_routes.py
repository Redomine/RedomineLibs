# -*- coding: utf-8 -*-
"""Replace only unchanged diagnostic curves recorded by this sandbox."""
import io
import json
import os


def recorded_lines(folder, document_path, view_id, region_id):
    if not document_path or not os.path.isdir(folder):
        return
    expected = os.path.normcase(os.path.abspath(document_path))
    for name in os.listdir(folder):
        if not name.startswith('run-') or not name.endswith('.json'):
            continue
        try:
            with io.open(os.path.join(folder, name), encoding='utf-8') as stream:
                data = json.load(stream)
        except (IOError, ValueError):
            continue
        if (not data.get('model_committed') or data.get('region_id') != region_id or
                data.get('view_id') != view_id or not data.get('document_path') or
                os.path.normcase(os.path.abspath(data['document_path'])) != expected):
            continue
        route, identifiers = data.get('route', {}), data.get('line_ids', {})
        for side in ('right', 'left'):
            vertices = route.get('branches', {}).get(side, {}).get('vertices', [])
            segments = [(a, b) for a, b in zip(vertices, vertices[1:])
                        if abs(a[0] - b[0]) > 0.001 or abs(a[1] - b[1]) > 0.001]
            ids = identifiers.get(side, [])
            if len(ids) == len(segments):
                for identifier, segment in zip(ids, segments):
                    yield identifier, segment
        bridge = route.get('join', {}).get('bridge')
        if bridge and len(identifiers.get('bridge', [])) == 1:
            yield identifiers['bridge'][0], bridge


def matches_segment(curve, start, end, tolerance):
    a, b = curve.GetEndPoint(0), curve.GetEndPoint(1)
    return ((a.DistanceTo(start) <= tolerance and b.DistanceTo(end) <= tolerance) or
            (a.DistanceTo(end) <= tolerance and b.DistanceTo(start) <= tolerance))


def replace_diagnostic_lines(document, view, region_id, world):
    from Autodesk.Revit import DB
    from run_journal import project_folder
    removed = []
    seen = set()
    for identifier, (a, b) in recorded_lines(
            project_folder(document), document.PathName, view.Id.GetIdValue(),
            region_id.GetIdValue()):
        if identifier in seen:
            continue
        element = document.GetElement(DB.ElementId(identifier))
        if (not isinstance(element, DB.DetailCurve) or
                element.OwnerViewId != view.Id or
                not isinstance(element.GeometryCurve, DB.Line)):
            continue
        if not matches_segment(element.GeometryCurve, world(a), world(b), 0.001 / 304.8):
            continue
        document.Delete(element.Id)
        seen.add(identifier)
        removed.append(identifier)
    return removed
