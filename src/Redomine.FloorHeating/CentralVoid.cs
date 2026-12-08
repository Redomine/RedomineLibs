using System;
using System.Collections.Generic;
using System.Linq;
using static System.Math;
using static Redomine.FloorHeating.Geometry;

namespace Redomine.FloorHeating
{
    // Components of the space outside the heating strips. Coordinates come
    // from the actual contour and strip edges, without a sampling-grid size.
    internal sealed class CentralVoid
    {
        private readonly double[] xs, ys;
        private readonly int[,] labels;
        private readonly int selected;

        internal CentralVoid(SpiralRoute route, Point2[] contour, double spacing, Action poll)
        {
            var pipes = Segments(route.Right).Concat(Segments(route.Left)).ToList();
            if (route.Bridge.HasValue)
                pipes.Add(route.Bridge.Value);
            double half = spacing / 2;
            double[] Coordinates(int axis) => contour.Select(p => p[axis]).Concat(pipes.SelectMany(s =>
                new[] { Low(s, axis) - half, High(s, axis) + half })).Distinct().OrderBy(x => x).ToArray();
            xs = Coordinates(0);
            ys = Coordinates(1);
            int nx = xs.Length - 1, ny = ys.Length - 1;
            labels = new int[nx, ny];
            // Rectangular strip union with end caps is conservative around
            // elbows and seals corridors whose width equals one pipe pitch.
            for (int x = 0; x < nx; x++)
            for (int y = 0; y < ny; y++)
            {
                poll();
                var middle = new Point2((xs[x] + xs[x + 1]) / 2, (ys[y] + ys[y + 1]) / 2);
                bool blocked = !Inside(middle, contour) || pipes.Any(s =>
                    middle.X > Low(s, 0) - half - Tol && middle.X < High(s, 0) + half + Tol &&
                    middle.Y > Low(s, 1) - half - Tol && middle.Y < High(s, 1) + half + Tol);
                labels[x, y] = blocked ? -1 : 0;
            }
            var closure = route.Bridge ?? new Segment2(route.Right.Last(), route.Left.Last());
            var boundary = Segments(contour, true).ToArray();
            int component = 0;
            double closest = double.PositiveInfinity, largest = 0;
            for (int x = 0; x < nx; x++)
            for (int y = 0; y < ny; y++)
            {
                if (labels[x, y] != 0)
                    continue;
                int label = ++component;
                double distance = double.PositiveInfinity, area = 0;
                bool touchesBoundary = false;
                var queue = new Queue<(int x, int y)>();
                labels[x, y] = label;
                queue.Enqueue((x, y));
                while (queue.Count > 0)
                {
                    poll();
                    var cell = queue.Dequeue();
                    double dx = Max(0, Max(xs[cell.x] - High(closure, 0), Low(closure, 0) - xs[cell.x + 1]));
                    double dy = Max(0, Max(ys[cell.y] - High(closure, 1), Low(closure, 1) - ys[cell.y + 1]));
                    distance = Min(distance, dx * dx + dy * dy);
                    area += (xs[cell.x + 1] - xs[cell.x]) * (ys[cell.y + 1] - ys[cell.y]);
                    touchesBoundary |= boundary.Any(edge => edge.Horizontal
                        ? (Abs(edge.Start.Y - ys[cell.y]) <= Tol || Abs(edge.Start.Y - ys[cell.y + 1]) <= Tol) &&
                          Min(High(edge, 0), xs[cell.x + 1]) > Max(Low(edge, 0), xs[cell.x]) + Tol
                        : (Abs(edge.Start.X - xs[cell.x]) <= Tol || Abs(edge.Start.X - xs[cell.x + 1]) <= Tol) &&
                          Min(High(edge, 1), ys[cell.y + 1]) > Max(Low(edge, 1), ys[cell.y]) + Tol);
                    void Visit(int a, int b)
                    {
                        if (a < 0 || b < 0 || a >= nx || b >= ny || labels[a, b] != 0)
                            return;
                        labels[a, b] = label;
                        queue.Enqueue((a, b));
                    }
                    Visit(cell.x - 1, cell.y); Visit(cell.x + 1, cell.y);
                    Visit(cell.x, cell.y - 1); Visit(cell.x, cell.y + 1);
                }
                if (!touchesBoundary && (distance < closest - Tol * Tol ||
                    (Abs(distance - closest) <= Tol * Tol && area > largest)))
                {
                    closest = distance;
                    largest = area;
                    selected = label;
                }
            }
        }

        internal bool Contains(Point2 point)
        {
            if (selected == 0)
                return false;
            int x = Array.BinarySearch(xs, point.X), y = Array.BinarySearch(ys, point.Y);
            x = x < 0 ? ~x - 1 : x;
            y = y < 0 ? ~y - 1 : y;
            return x >= 0 && y >= 0 && x < labels.GetLength(0) && y < labels.GetLength(1) && labels[x, y] == selected;
        }
    }
}
