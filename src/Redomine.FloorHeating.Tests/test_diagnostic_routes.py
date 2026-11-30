import glob
import io
import json
import math
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, glob.glob(os.path.join(ROOT, 'RedomineLibs.extension',
                                       'RedomineLibs.tab', '*.panel',
                                       'FloorHeatingTurnSandbox.pushbutton'))[0])
from diagnostic_routes import recorded_lines, matches_segment


class DiagnosticTests(unittest.TestCase):
    def test_only_committed_matching_document_view_and_region_are_selected(self):
        folder = tempfile.mkdtemp(prefix='floor-diagnostic-test-')
        path = os.path.join(folder, 'run-test.json')
        data = {'model_committed': True, 'document_path': 'C:/model.rvt',
                'region_id': 10, 'view_id': 20,
                'line_ids': {'right': [31], 'left': [32, 33]},
                'route': {'branches': {'right': {'vertices': [[0, 0], [10, 0]]},
                                       'left': {'vertices': [[0, 0], [0, 10]]}}}}
        try:
            with io.open(path, 'w', encoding='utf-8') as stream:
                stream.write(json.dumps(data))
            self.assertEqual([31], [i for i, _ in recorded_lines(folder, 'C:/model.rvt', 20, 10)])
            for model, view, region in [('C:/other.rvt', 20, 10),
                                        ('C:/model.rvt', 21, 10),
                                        ('C:/model.rvt', 20, 11), ('', 20, 10)]:
                self.assertEqual([], list(recorded_lines(folder, model, view, region)))
            data['model_committed'] = False
            with io.open(path, 'w', encoding='utf-8') as stream:
                stream.write(json.dumps(data))
            self.assertEqual([], list(recorded_lines(folder, 'C:/model.rvt', 20, 10)))
        finally:
            os.unlink(path)
            os.rmdir(folder)

    def test_changed_curve_is_preserved_and_reversed_curve_matches(self):
        class Point(object):
            def __init__(self, x, y):
                self.x, self.y = x, y
            def DistanceTo(self, other):
                return math.hypot(self.x - other.x, self.y - other.y)
        class Curve(object):
            def GetEndPoint(self, i):
                return [Point(10, 0), Point(0, 0)][i]
        self.assertTrue(matches_segment(Curve(), Point(0, 0), Point(10, 0), 0.001))
        self.assertFalse(matches_segment(Curve(), Point(0, 0), Point(11, 0), 0.001))


if __name__ == '__main__':
    unittest.main()
