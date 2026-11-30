# -*- coding: utf-8 -*-
"""Independent route invariants, limits and malformed geometry regressions."""
import glob
import math
import os
import random
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, glob.glob(os.path.join(ROOT, 'RedomineLibs.extension',
                                       'RedomineLibs.tab', '*.panel',
                                       'FloorHeatingTurnSandbox.pushbutton'))[0])
from single_serpentine import build_single_serpentine_route
from serpentine_walk import build_serpentine_route
from serpentine_validation import validate_route, check_path
from vector_walk import start_at_calculated_entries, _valid_join, limit_route_length
from route_coverage import measure_coverage


class ContractTests(unittest.TestCase):
    builders = (build_single_serpentine_route, build_serpentine_route)
    polygon = [(0, 0), (4900, 0), (4900, 3600), (0, 3600)]

    def build(self, builder, **options):
        settings = dict(spacing_mm=200)
        settings.update(options)
        return start_at_calculated_entries(builder(
            self.polygon, (2550, 0), (2350, 0), (0, 1),
            settings.pop('max_turns', 100), **settings))

    def independent_chain_check(self, route, budget=None):
        right = route['branches']['right']['vertices']
        left = route['branches']['left']['vertices']
        self.assertTrue(route['join']['connected'])
        if route['join'].get('bridge'):
            self.assertEqual(set(map(tuple, route['join']['bridge'])),
                             set([tuple(right[-1]), tuple(left[-1])]))
            chain = right + list(reversed(left))
        else:
            self.assertEqual(tuple(right[-1]), tuple(left[-1]))
            chain = right + list(reversed(left[:-1]))
        length = sum(math.hypot(b[0] - a[0], b[1] - a[1])
                     for a, b in zip(chain, chain[1:]))
        self.assertAlmostEqual(length, route['length_mm'], places=5)
        if budget:
            self.assertLessEqual(length, budget + 0.001)
        # Only the two original inlets may have degree one. All interior
        # vertices must appear once; repeated points create branches/rings.
        self.assertEqual(len(chain), len(set(map(tuple, chain))))

    def test_length_limit_keeps_a_closed_chain_including_bridge(self):
        for builder in self.builders:
            full = self.build(builder)
            for budget in (12000, 25000, 40000):
                route = self.build(builder, max_length_mm=budget)
                self.independent_chain_check(route, budget)
                self.assertTrue(route['length_limit_hit'])
                self.assertLess(route['length_mm'], full['length_mm'])
            with self.assertRaises(ValueError):
                self.build(builder, max_length_mm=100)
            replayed = limit_route_length(full, 25000, include_bridge=False)
            self.independent_chain_check(replayed, 25000)
            self.assertTrue(replayed['length_limit_hit'])

    def test_turn_limits_include_final_connection(self):
        for builder in self.builders:
            successes = 0
            for limit in range(0, 18):
                try:
                    route = self.build(builder, max_turns=limit)
                except ValueError:
                    continue
                successes += 1
                self.independent_chain_check(route)
                for side in ('right', 'left'):
                    points = list(route['branches'][side]['vertices'])
                    if route['join'].get('bridge'):
                        other = 'left' if side == 'right' else 'right'
                        points.append(route['branches'][other]['vertices'][-1])
                    directions = [(b[0] - a[0], b[1] - a[1])
                                  for a, b in zip(points, points[1:])]
                    turns = sum(abs(a[0] * b[1] - a[1] * b[0]) > 0.001
                                for a, b in zip(directions, directions[1:]))
                    self.assertLessEqual(turns, limit)
                    self.assertEqual(turns, route['turns_by_branch'][side])
            self.assertGreater(successes, 5)

    def test_nonfinite_invalid_and_fractional_parameters(self):
        for builder in self.builders:
            for options in (dict(spacing_mm=float('nan')), dict(offset_mm=float('inf')),
                            dict(max_turns=float('nan')), dict(max_turns=2.5),
                            dict(max_length_mm=-1), dict(min_segment_mm=float('nan')),
                            dict(spacing_mm=0), dict(spacing_mm=1, min_segment_mm=2)):
                with self.assertRaises(ValueError):
                    self.build(builder, **options)
            self.independent_chain_check(self.build(builder, max_turns=100.0))
        with self.assertRaises(ValueError):
            self.build(build_serpentine_route, max_rounds=2.5)

    def test_invalid_contours_and_collapsed_offset(self):
        shapes = [[(0, 0), (300, 0), (300, 2000), (0, 2000)],
                  [(0, 0), (2000, 0), (2500, 2000), (0, 2000)],
                  [(0, 0), (2000, 0), (2000, 2000), (1000, 2000),
                   (1000, -1000), (0, -1000)],
                  [(0, 0), (float('nan'), 0), (2000, 2000), (0, 2000)]]
        for builder in self.builders:
            for polygon in shapes:
                with self.assertRaises(ValueError):
                    builder(polygon, (400, 0), (200, 0), (0, 1), 100, spacing_mm=200)

    def test_short_inner_turn_does_not_require_outer_turn_clearance(self):
        polygon = [(0, 0), (4000, 0), (4000, 1500), (0, 1500)]
        route = start_at_calculated_entries(build_serpentine_route(
            polygon, (3800, 0), (3600, 0), (0, 1), 100, spacing_mm=200))
        self.independent_chain_check(route)
        # Four long passes must fit after the initial turn at the feed edge.
        runs = [abs(b[0] - a[0]) for branch in route['branches'].values()
                for a, b in zip(branch['vertices'], branch['vertices'][1:])]
        self.assertGreaterEqual(sum(length > 3000 for length in runs), 4)
        self.assertGreater(measure_coverage(route, 200)['ratio'], 0.70)

    def test_final_segments_must_meet_without_overlap(self):
        contour = [(0, 0), (3000, 0), (3000, 3000), (0, 3000)]
        cases = [([(100, 100), (2000, 100)], [(1000, 100), (2000, 100)], None),
                 ([(100, 100), (500, 100)], [(100, 1000), (500, 1000)], None),
                 ([(100, 100), (500, 100)], [(100, 1000), (500, 1000)],
                  [(600, 100), (600, 1000)]),
                 ([(100, 100), (500, 100)], [(100, 1000), (1000, 1000)],
                  [(500, 100), (1000, 1000)])]
        for right, left, bridge in cases:
            valid, reason = _valid_join(right, left, bridge, contour, 100, 1, True)
            self.assertFalse(valid, reason)

    def test_varied_rectangles_in_all_four_orientations(self):
        rng = random.Random(217)
        for case in range(32):
            width, height = rng.uniform(1300, 6500), rng.uniform(1300, 6500)
            pitch, offset = rng.choice([100, 150, 200, 250, 300]), rng.choice([100, 150, 200])
            center = rng.uniform(offset + pitch / 2.0, width - offset - pitch / 2.0)
            forward = rng.choice([True, False])
            angle = case % 4
            def rotate(point):
                x, y = point
                for unused in range(angle):
                    x, y = -y, x
                return x, y
            def point(p):
                x, y = rotate(p)
                return x + 271234.125, y - 49765.25
            polygon = [point(p) for p in [(0, 0), (width, 0), (width, height), (0, height)]]
            for builder in self.builders:
                route = start_at_calculated_entries(builder(
                    polygon, point((center + pitch / 2.0, 0)),
                    point((center - pitch / 2.0, 0)), rotate((0, 1)), 100,
                    left_to_right=not forward if angle == 2 else forward,
                    spacing_mm=pitch, offset_mm=offset))
                self.independent_chain_check(route)
                validate_route(route, 1, 100)


if __name__ == '__main__':
    unittest.main()
