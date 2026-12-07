# -*- coding: utf-8 -*-
"""Rigid, orientation-preserving coordinates derived only from the boundary."""
from __future__ import division
import math
from floor_heating_geometry import TOLERANCE


class SpiralFrame(object):
    def __init__(self, polygon):
        self.origin = polygon[0]
        edge = next(((p[0] - self.origin[0], p[1] - self.origin[1])
                     for p in polygon[1:]
                     if math.hypot(p[0] - self.origin[0], p[1] - self.origin[1]) > TOLERANCE), None)
        if edge is None:
            raise ValueError(u"Вырожденная граница области.")
        length = math.hypot(*edge)
        self.x = (edge[0] / length, edge[1] / length)
        self.y = (-self.x[1], self.x[0])
        local = [self.point(p) for p in polygon]
        for a, b in zip(local, local[1:] + local[:1]):
            if min(abs(a[0] - b[0]), abs(a[1] - b[1])) > TOLERANCE:
                raise ValueError(u"Для улитки стороны области должны быть взаимно перпендикулярны или параллельны.")

    def vector(self, v):
        return (sum(v[i] * self.x[i] for i in (0, 1)),
                sum(v[i] * self.y[i] for i in (0, 1)))

    def point(self, p):
        return self.vector((p[0] - self.origin[0], p[1] - self.origin[1]))

    def restore(self, p):
        return tuple(self.origin[i] + self.x[i] * p[0] + self.y[i] * p[1] for i in (0, 1))

    def end(self, end):
        item = dict(end)
        item["point"] = self.point(end["point"])
        if end["direction_vector"] is not None:
            item["direction_vector"] = self.vector(end["direction_vector"])
        return item

    def describe(self):
        return {"origin": self.origin, "x": self.x, "y": self.y}
