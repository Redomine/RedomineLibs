# -*- coding: utf-8 -*-
"""Offline geometry regressions for both serpentine modes (no Revit mocks)."""
import glob
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
BUNDLE = glob.glob(os.path.join(ROOT, 'RedomineLibs.extension',
                               'RedomineLibs.tab', '*.panel',
                               'FloorHeatingTurnSandbox.pushbutton'))[0]
sys.path.insert(0, BUNDLE)
from single_serpentine import build_single_serpentine_route, _continuation_distance
from serpentine_walk import build_serpentine_route
from vector_walk import (start_at_calculated_entries, _valid_join,
                         _segment_inside_contour)
from route_coverage import measure_coverage


class SerpentineTests(unittest.TestCase):
    builders = (build_single_serpentine_route, build_serpentine_route)

    def check_route(self, build, center, clockwise=False, downward=False,
                    translate=0, reverse_polygon=False, rotated=False):
        sign = -1 if downward else 1
        def point(x, y):
            result = (x + translate, sign * y - translate)
            return (-result[1], result[0]) if rotated else result
        polygon = [point(x, y) for x, y in
                   [(0, 0), (4900, 0), (4900, 3600), (0, 3600)]]
        if reverse_polygon:
            polygon.reverse()
        route = build(polygon, point(center + sign * 100, 0),
                      point(center - sign * 100, 0),
                      (-sign, 0) if rotated else (0, sign), 100,
                      left_to_right=not clockwise, spacing_mm=200)
        route = start_at_calculated_entries(route)
        self.assertTrue(route['join']['connected'])
        valid, reason = _valid_join(route['branches']['right']['vertices'],
                                    route['branches']['left']['vertices'],
                                    route['join'].get('bridge'),
                                    route['contour'], 200, 1,
                                    route.get('allow_contour_compression', False))
        self.assertTrue(valid, reason)
        if build is build_single_serpentine_route:
            self.assert_right_angle_join(route)
            self.assert_equal_entry_depths(route)
        for branch in route['branches'].values():
            vertices = branch['vertices']
            self.assertTrue(all(_segment_inside_contour(a, b, route['contour'])
                                for a, b in zip(vertices[1:], vertices[2:])))
        self.assertGreater(measure_coverage(route, 200)['ratio'], 0.85)
        return route

    def assert_equal_entry_depths(self, route):
        header = route['journal'][0]
        normal = header['entry_direction']
        entries = {}
        for event in route['journal']:
            if event['action'] == 'single_serpentine_join':
                entries[event['first_branch']] = event['first_entry']
                entries[event['second_branch']] = event['second_entry']
            elif event['action'] == 'entry':
                entries[event['branch']] = event['corrected']
        for side in ('right', 'left'):
            start = header[side + '_start']
            depth = sum((entries[side][i] - start[i]) * normal[i]
                        for i in (0, 1))
            self.assertAlmostEqual(header['offset_mm'], depth, places=5)

    def assert_right_angle_join(self, route):
        right = route['branches']['right']['vertices']
        left = route['branches']['left']['vertices']
        self.assertEqual(right[-1], left[-1])
        a = (right[-1][0] - right[-2][0], right[-1][1] - right[-2][1])
        b = (left[-1][0] - left[-2][0], left[-1][1] - left[-2][1])
        self.assertAlmostEqual(0, a[0] * b[0] + a[1] * b[1], places=3)
        contour = min((right, left), key=len)
        previous = (contour[-2][0] - contour[-3][0],
                    contour[-2][1] - contour[-3][1])
        terminal = (contour[-1][0] - contour[-2][0],
                    contour[-1][1] - contour[-2][1])
        normal = route['journal'][0]['entry_direction']
        self.assertAlmostEqual(0, terminal[0] * normal[1] -
                               terminal[1] * normal[0], places=3)
        self.assertGreater(abs(terminal[0] * normal[0] + terminal[1] * normal[1]), 0)
        # The contour may be straight through its entry, or make an L.
        # Its last two turns must never form a terminal U-shaped cap.
        self.assertGreaterEqual(previous[0] * terminal[0] +
                                previous[1] * terminal[1], 0)

    def test_entries_near_either_edge_and_center(self):
        for build in self.builders:
            for center in (300, 300.5, 362.209412152, 500, 2450, 4600):
                for clockwise in (False, True):
                    self.check_route(build, center, clockwise)

    def test_downward_entries_translation_and_polygon_winding(self):
        for build in self.builders:
            for clockwise in (False, True):
                for center in (300, 2450, 4600):
                    self.check_route(build, center, clockwise, True,
                                     281234.123, True)

    def test_horizontal_entries_and_subspacing_contour_approach(self):
        for build in self.builders:
            for downward in (False, True):
                for clockwise in (False, True):
                    for center in (300.5, 362.209412152, 2450, 4600):
                        self.check_route(build, center, clockwise, downward,
                                         281234.123, True, True)

    def test_small_turn_budget_is_respected_or_rejected(self):
        for build in self.builders:
            for limit in (0, 1, 2, 4):
                try:
                    route = build([(0, 0), (4900, 0), (4900, 3600), (0, 3600)],
                                  (2550, 0), (2350, 0), (0, 1), limit,
                                  spacing_mm=200)
                except ValueError:
                    continue
                self.assertTrue(route['join']['connected'])
                self.assertLessEqual(max(route['turns_by_branch'].values()), limit)

    def test_widening_above_a_shoulder_between_lane_levels(self):
        # Shoulder height deliberately differs from a multiple of the pitch.
        base = [(0, 0), (2400, 0), (2400, 4300), (5100, 4300),
                (5100, 6900), (0, 6900)]
        for rotate in (False, True):
            for mirror in (False, True):
                def point(p):
                    x, y = p
                    x = -x if mirror else x
                    return (-y, x) if rotate else (x, y)
                route = start_at_calculated_entries(build_single_serpentine_route(
                    [point(p) for p in base], point((200 if mirror else 400, 0)),
                    point((400 if mirror else 200, 0)),
                    (-1, 0) if rotate else (0, 1), 100,
                    left_to_right=not mirror, spacing_mm=200))
                self.assertTrue(route['join']['connected'])
                self.assertGreater(measure_coverage(route, 200)['ratio'], 0.88)
                self.assert_right_angle_join(route)
                # Check that runs fill the extension, beyond the stem's wall.
                vertices = route['branches']['left' if mirror else 'right']['vertices']
                local_x = [p[1] if rotate else p[0] for p in vertices]
                self.assertGreater(max(abs(x) for x in local_x), 4500)
                for branch in route['branches'].values():
                    v = branch['vertices']
                    self.assertTrue(all(_segment_inside_contour(a, b, route['contour'])
                                        for a, b in zip(v[1:], v[2:])))

    def test_continuation_does_not_jump_an_exterior_interval(self):
        contour = [(0, 0), (5000, 0), (5000, 4000), (3500, 4000),
                   (3500, 1500), (1500, 1500), (1500, 4000), (0, 4000)]
        self.assertEqual(1000, _continuation_distance((500, 2500), (1, 0), contour))
        widening = [(0, 0), (2000, 0), (2000, 2100), (4500, 2100),
                    (4500, 5000), (0, 5000)]
        self.assertEqual(3000, _continuation_distance((2000, 2000), (0, 1), widening))
        valid, reason = _valid_join(
            [(2000, 2000), (2000, 4000)],
            [(0, 1000), (0, 4000), (2000, 4000)], None, widening, 200, 1)
        self.assertTrue(valid, reason)

    def test_contour_shoulder_and_sweep_from_both_ends(self):
        # A wing on the return side and another on the sweep side.
        polygon = [(0, 0), (2600, 0), (2600, 900), (3700, 900),
                   (3700, 2100), (2600, 2100), (2600, 3400),
                   (-1200, 3400), (-1200, 2200), (0, 2200)]
        for downward in (False, True):
            for rotated in (False, True):
                def point(p):
                    return (-p[1], p[0]) if rotated else p
                y = 3400 if downward else 0
                sign = -1 if downward else 1
                route = start_at_calculated_entries(build_single_serpentine_route(
                    [point(p) for p in polygon],
                    point((200 if downward else 400, y)),
                    point((400 if downward else 200, y)),
                    (-sign, 0) if rotated else (0, sign), 100,
                    left_to_right=not (rotated and downward), spacing_mm=200))
                self.assertGreater(measure_coverage(route, 200)['ratio'], 0.84)
                self.assert_right_angle_join(route)
                self.assert_equal_entry_depths(route)
                snake, boundary = sorted(
                    (b['vertices'] for b in route['branches'].values()),
                    key=len, reverse=True)
                if rotated:
                    snake = [(p[1], -p[0]) for p in snake]
                    boundary = [(p[1], -p[0]) for p in boundary]
                for a, b in zip(snake, snake[1:]):
                    if abs(a[0] - b[0]) < 0.001:
                        self.assertAlmostEqual(200, abs(a[1] - b[1]), places=5)
                # The boundary must actually round the shoulder. A straight
                # shortcut inside the room would pass an inside-only check.
                self.assertIn((-1000.0, 2400.0), boundary)
                self.assertGreaterEqual(sum(
                    1 for a, b in zip(snake, snake[1:])
                    if abs(a[1] - b[1]) < 0.001 and min(a[0], b[0]) < 0 and
                    max(a[0], b[0]) - min(a[0], b[0]) > 1000), 2)
                for branch in route['branches'].values():
                    v = branch['vertices']
                    self.assertTrue(all(_segment_inside_contour(a, b, route['contour'])
                                        for a, b in zip(v[1:], v[2:])))

    def test_compression_never_allows_a_self_intersection_or_backtrack(self):
        contour = [(0, 0), (2000, 0), (2000, 2000), (0, 2000)]
        for right in ([(400, 0), (400, 200), (1200, 200), (1200, 600),
                       (400, 600), (400, 200), (200, 200)],
                      [(400, 0), (400, 200), (1000, 200), (500, 200), (200, 200)]):
            valid, reason = _valid_join(right, [(200, 0), (200, 200)],
                                        None, contour, 200, 1, True)
            self.assertFalse(valid)


if __name__ == '__main__':
    unittest.main()
