# -*- coding: utf-8 -*-
"""Offline IronPython replay. Compare-Spiral.ps1 supplies the assemblies and selected journals."""
from __future__ import division, print_function

import io
import json
import math
import os
from collections import namedtuple

import clr
from System import Array
from System.Diagnostics import Stopwatch
from System.Reflection import Assembly
from System.Security.Cryptography import SHA256
from System import BitConverter


TOL_MM = 0.001
Result = namedtuple("Result", "right left bridge coverage status pocket")


def bind(payload):
    assembly = Assembly.Load(payload)
    return [clr.GetPythonType(assembly.GetType("Redomine.FloorHeating." + name, True))
            for name in ("Point2", "SpiralRequest", "SpiralSolver")]


def fingerprint(payload):
    sha = SHA256.Create()
    try:
        return BitConverter.ToString(sha.ComputeHash(payload)).replace("-", "")[:12]
    finally:
        sha.Dispose()


def make_request(types, doc):
    point, request, _ = types
    settings = doc["settings"]
    if settings["algorithm"] != "spiral":
        raise ValueError("not a spiral journal")
    header = doc["route"]["journal"][0]
    if header["action"] != "input":
        raise ValueError("missing input event")
    ends = {end["pipe_id"]: end["point"] for end in doc["free_ends"]}
    r = request()
    r.Polygon = Array[point]([point(*p) for p in header["polygon"]])
    r.RightStart = point(*ends[doc["right_pipe_id"]])
    r.LeftStart = point(*ends[doc["left_pipe_id"]])
    r.EntryDirection = point(*doc["entry_direction"])
    r.SpacingMm, r.OffsetMm = header["spacing_mm"], header["offset_mm"]
    r.MinimumSegmentMm, r.MaximumTurns = header["min_segment_mm"], header["max_turns"]
    r.MaximumLengthMm = 1000 * settings["max_length_m"]
    r.Clockwise = header["clockwise"]
    if hasattr(r, 'FillCenterWithSerpentine'):
        r.FillCenterWithSerpentine = settings.get('fill_center_serpentine', False)
    if hasattr(r, 'VoidFillMode'):
        r.VoidFillMode = settings.get('void_fill_mode', 'all' if settings.get(
            'fill_center_serpentine', False) else 'ignore')
    return r


def coords(points):
    return [(p.X, p.Y) for p in points]


def same_path(a, b):
    return len(a) == len(b) and all(math.hypot(x - xx, y - yy) <= TOL_MM
                                    for (x, y), (xx, yy) in zip(a, b))


def same_geometry(a, b):
    return (same_path(a.right, b.right) and same_path(a.left, b.left) and
            (same_path(a.bridge, b.bridge) or same_path(a.bridge, b.bridge[::-1])))


def top_projection(contour, segments, half):
    # Optional historical metric for a rectangle with one rectangular upper projection.
    # Both shoulders must share the same level and the cap must lie between them.
    xs = sorted(set(round(p[0], 6) for p in contour))
    ys = sorted(set(round(p[1], 6) for p in contour))
    if len(contour) != 8 or len(xs) != 4 or len(ys) != 3:
        return None
    left, x0, x1, right = xs
    bottom, y0, y1 = ys
    corners = set((round(x, 6), round(y, 6)) for x, y in contour)
    if corners != {(left, bottom), (right, bottom), (left, y0), (right, y0),
                   (x0, y0), (x1, y0), (x0, y1), (x1, y1)}:
        return None
    rects = []
    for (x, y), (xx, yy) in segments:
        if abs(y - yy) <= TOL_MM:
            a, b, c, d = min(x, xx), max(x, xx), y - half, y + half
        else:
            a, b, c, d = x - half, x + half, min(y, yy), max(y, yy)
        a, b, c, d = max(a, x0), min(b, x1), max(c, y0), min(d, y1)
        if a < b and c < d:
            rects.append((a, b, c, d))
    cuts = sorted(set([x0, x1] + [v for r in rects for v in r[:2]]))
    area = 0.0
    for a, b in zip(cuts, cuts[1:]):
        end = y0
        for c, d in sorted((c, d) for x, xx, c, d in rects if x <= (a + b) / 2 < xx):
            area += (b - a) * max(0, d - max(end, c))
            end = max(end, d)
    return 100 * area / ((x1 - x0) * (y1 - y0))


def measure(solver, request):
    clock = Stopwatch.StartNew()
    route = solver.Calculate(request)
    clock.Stop()
    right, left = coords(route.Right), coords(route.Left)
    bridge = coords([route.Bridge.Start, route.Bridge.End]) if route.Bridge is not None else []
    segments = list(zip(right, right[1:])) + list(zip(left, left[1:])) + list(zip(bridge, bridge[1:]))
    length = sum(math.hypot(x - xx, y - yy) for (x, y), (xx, yy) in segments)
    if abs(length - route.LengthMm) > TOL_MM:
        raise ValueError("reported length differs from branches and bridge")
    if route.Connected:
        tips = [right[-1], left[-1]]
        joined = (same_path(tips, bridge) or same_path(tips, bridge[::-1])) if bridge else same_path(right[-1:], left[-1:])
        if not joined:
            raise ValueError("reported closure differs from endpoints")
    status = "closed" if route.Connected else "open"
    if route.LengthLimitHit:
        status += "/length"
    if route.TimeLimitHit:
        status += "/time"
    pocket = top_projection(coords(route.Contour), segments, request.SpacingMm / 2) if show_projection else None
    return clock.Elapsed.TotalSeconds, Result(right, left, bridge, 100 * route.Coverage.Ratio, status, pocket)


def median(values):
    values = sorted(values)
    return (values[(len(values) - 1) // 2] + values[len(values) // 2]) / 2


def compare(path, assemblies):
    with io.open(path, encoding="utf-8-sig") as stream:
        doc = json.load(stream)
    region = doc["region_id"]
    requests = [make_request(types, doc) for types in assemblies]
    del doc
    times = [[], []]
    last = [None, None]
    varied = [False, False]
    for trial in range(repeats + 1):
        for side in ((0, 1) if trial % 2 == 0 else (1, 0)):
            try:
                seconds, result = measure(assemblies[side][2], requests[side])
            except Exception as error:
                raise ValueError(u"{0} ({1}): {2}".format(region, ("before", "after")[side], error))
            if trial:
                times[side].append(seconds)
                if not same_geometry(last[side], result) or last[side].status != result.status:
                    varied[side] = True
            last[side] = result
    a, b = last
    row = "{0} | {1:.2f} -> {2:.2f} | {3:.3f} -> {4:.3f} | {5} -> {6} | {7}".format(
        region, a.coverage, b.coverage, median(times[0]), median(times[1]), a.status, b.status,
        "same" if same_geometry(a, b) else "changed")
    if show_projection:
        row += " | " + " -> ".join("n/a" if r.pocket is None else "{0:.2f}".format(r.pocket) for r in last)
    if any(varied):
        row += " | varies between runs"
    print(row)


print("DLL (SHA-256): {0} -> {1}".format(fingerprint(before_bytes), fingerprint(after_bytes)))
assemblies = [bind(before_bytes), bind(after_bytes)]
print("Region | coverage % | median s | closure | geometry" + (" | top projection %" if show_projection else ""))
failed = 0
for path in journal_files:
    try:
        compare(path, assemblies)
    except Exception as error:
        print(u"{0} | ERROR | {1}".format(os.path.basename(path), error))
        failed += 1
if failed:
    raise ValueError("Failed journals: {0}".format(failed))
