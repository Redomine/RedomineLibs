using System.Collections.Generic;
using System.Linq;
using static System.Math;
using static Redomine.FloorHeating.Geometry;

namespace Redomine.FloorHeating
{
    internal sealed partial class Search
    {
        // Replace a straight run bordering a wider internal gap with a train
        // of U bends. Endpoints and the original circuit closure stay fixed.
        internal void FillCenter(SpiralRoute route)
        {
            // Keep the original progression after splicing: added zigzags must
            // not make an earlier coil appear later than its neighbours.
            var ranks = new[] { Progress(route.Right), Progress(route.Left) };
            // Freeze the selected pocket before splicing so subsequent fills
            // cannot jump to a different cavity after the centre is occupied.
            var central = centralVoidOnly ? new CentralVoid(route, contour, spacing, () => Poll()) : null;
            bool budgetBlocked = false;
            bool filledAny = false;
            while (true)
            {
                var original = new[] { route.Right, route.Left };
                var occupied = Segments(route.Right).Concat(Segments(route.Left)).ToList();
                if (route.Bridge.HasValue)
                    occupied.Add(route.Bridge.Value);
                var occupiedRanks = ranks[0].Concat(ranks[1]).ToList();
                if (route.Bridge.HasValue)
                    occupiedRanks.Add(double.NegativeInfinity);
                var winner = original;
                var bestArea = route.Coverage;
                double bestLength = route.LengthMm;
                int chosenSide = -1;
                double bestProgress = double.NegativeInfinity;
                bool usedFallback = false;
                // Exhaust preferred (later-coil) insertions before considering
                // earlier coils. In the fallback pass coverage decides.
                for (int pass = 0; pass < 2; pass++)
                {
                    for (int side = 0; side < 2; side++)
                    for (int index = 1; index < original[side].Length; index++)
                    {
                        Poll(true);
                        var segment = new Segment2(original[side][index - 1], original[side][index]);
                        double progress = ranks[side][index - 1];
                        var u = segment.Unit;
                        int count = (int)Floor((segment.Length - spacing + Tol) / (2 * spacing));
                        if (count < 1)
                            continue;
                        foreach (var inward in new[] { u.Left, u.Right })
                        {
                            double DepthAt(double start, double width)
                            {
                                double depth = CenterDepth(segment, inward, start, start + width, occupied, pass == 0 ? occupiedRanks : null, progress);
                                var bottom = segment.Start + u * (start + width / 2) + inward * depth;
                                return central == null || central.Contains(bottom) ? depth : 0;
                            }
                            var depths = new List<double>();
                            for (int tooth = 0; tooth < count; tooth++)
                            {
                                Poll();
                                double start = (2 * tooth + 1) * spacing;
                                depths.Add(DepthAt(start, spacing));
                            }
                            // Each contiguous free interval gets its own uniform
                            // grid. Share the remainder among both end margins,
                            // U widths and the distances between adjacent U bends.
                            for (int firstTooth = 0; firstTooth < count; firstTooth++)
                            {
                                if (depths[firstTooth] < spacing - Tol)
                                    continue;
                                int lastTooth = firstTooth;
                                while (lastTooth + 1 < count && depths[lastTooth + 1] >= spacing - Tol)
                                    lastTooth++;
                                double lo = 2 * firstTooth * spacing;
                                double hi = lastTooth == count - 1 ? segment.Length : (2 * lastTooth + 3) * spacing;
                                var freeRun = new Segment2(segment.Start + u * lo, segment.Start + u * hi);
                                for (int take = lastTooth - firstTooth + 1; take >= 1; take--)
                                {
                                    Poll();
                                    double pitch = freeRun.Length / (2 * take + 1);
                                    var selected = Enumerable.Range(0, take).Select(tooth =>
                                    {
                                        double start = lo + (2 * tooth + 1) * pitch;
                                        return DepthAt(start, pitch);
                                    }).ToArray();
                                    if (selected.Any(d => d < spacing - Tol))
                                        continue;
                                    double extra = selected.Where(d => d >= spacing - Tol).Sum(d => 2 * d);
                                    if (extra <= Tol)
                                        continue;
                                    double spare = Max(0, maximumLength - route.LengthMm);
                                    double scale = Min(1, spare / extra);
                                    var path = CenterPath(original[side], index, freeRun, inward, selected, scale);
                                    if (path == null)
                                    {
                                        // Only call the budget limiting if an unscaled
                                        // insertion would actually be geometrically valid.
                                        var full = CenterPath(original[side], index, freeRun, inward, selected, 1);
                                        if (full != null)
                                        {
                                            var trial = new[] { original[0].ToList(), original[1].ToList() };
                                            trial[side] = full;
                                            if (Clear(trial[0], trial[1], route.Bridge, true))
                                                budgetBlocked = true;
                                        }
                                        continue;
                                    }
                                    var paths = new[] { original[0].ToList(), original[1].ToList() };
                                    paths[side] = path;
                                    if (Max(CountTurns(paths[0]), CountTurns(paths[1])) > maxTurns ||
                                        !Clear(paths[0], paths[1], route.Bridge, true))
                                        continue;
                                    double length = Segments(paths[0]).Concat(Segments(paths[1])).Sum(s => s.Length)
                                        + (route.Bridge?.Length ?? 0);
                                    if (length > maximumLength + Tol)
                                        continue;
                                    var area = Coverage(paths[0], paths[1], route.Bridge);
                                    if (area.CoveredAreaMm2 <= route.Coverage.CoveredAreaMm2 + Tol * Tol ||
                                        (pass == 0 && (progress < bestProgress - Tol ||
                                            (Abs(progress - bestProgress) <= Tol && area.CoveredAreaMm2 <= bestArea.CoveredAreaMm2 + Tol * Tol))) ||
                                        (pass == 1 && (area.CoveredAreaMm2 < bestArea.CoveredAreaMm2 - Tol * Tol ||
                                            (Abs(area.CoveredAreaMm2 - bestArea.CoveredAreaMm2) <= Tol * Tol && progress <= bestProgress))))
                                        continue;
                                    bestProgress = progress;
                                    bestArea = area;
                                    bestLength = length;
                                    winner = paths.Select(p => p.ToArray()).ToArray();
                                    chosenSide = side;
                                    usedFallback = pass == 1;
                                }
                                firstTooth = lastTooth;
                            }
                        }
                    }
                    if (chosenSide >= 0)
                        break;
                }
                var log = route.Journal.Where(e => chosenSide < 0 || e.Action != "abandoned_segment").ToList();
                if (chosenSide >= 0)
                {
                    var oldSegments = Segments(original[chosenSide]).ToArray();
                    var oldRanks = ranks[chosenSide];
                    ranks[chosenSide] = Segments(winner[chosenSide]).Select(segment =>
                    {
                        int source = System.Array.FindIndex(oldSegments, prior => On(segment.Start, prior) && On(segment.End, prior));
                        return source < 0 ? bestProgress : oldRanks[source];
                    }).ToList();
                    filledAny = true;
                    route.Right = winner[0];
                    route.Left = winner[1];
                    route.RightTurns = CountTurns(route.Right);
                    route.LeftTurns = CountTurns(route.Left);
                    route.LengthMm = route.FullLengthMm = bestLength;
                    bestArea.StripWidthMm = spacing;
                    var pair = new Pair(new Branch(0, route.Right.ToList(), normal), new Branch(1, route.Left.ToList(), normal));
                    bestArea.BoundaryLengthsMm = BoundaryCoverage(pair);
                    route.Coverage = bestArea;
                    log.Add(new SpiralEvent { Action = "center_serpentine_filled", Branch = SideName(chosenSide),
                        OldPath = original[chosenSide], NewPath = winner[chosenSide],
                        Choice = usedFallback ? "earlier_branch_best_coverage" : "later_branch" });
                    route.LengthLimitHit |= bestLength >= maximumLength - Tol;
                }
                else
                    log.Add(new SpiralEvent { Action = filledAny ? "void_serpentine_finished" : "center_serpentine_not_added",
                        Choice = budgetBlocked ? "length_limit" : "no_valid_free_space" });
                route.LengthLimitHit |= budgetBlocked;
                if (route.LengthLimitHit && !log.Any(e => e.Action == "length_limit_reached"))
                    log.Add(new SpiralEvent { Action = "length_limit_reached" });
                route.Journal = log;
                if (chosenSide < 0)
                    break;
            }
        }

        private static List<double> Progress(Point2[] path)
        {
            double distance = 0;
            return Segments(path).Select(s => { distance += s.Length; return distance; }).ToList();
        }

        private double CenterDepth(Segment2 baseline, Point2 n, double lo, double hi, List<Segment2> occupied, List<double> ranks, double progress)
        {
            var u = baseline.Unit;
            var origin = baseline.Start;
            var samples = new List<double> { lo, hi, (lo + hi) / 2 };
            samples.AddRange(contour.Select(p => (p - origin).Dot(u)).Where(t => t > lo && t < hi));
            double depth = samples.Min(t => Boundary(origin + u * t, n, contour));
            double facingDistance = double.PositiveInfinity;
            double facingProgress = double.NegativeInfinity;
            for (int obstacleIndex = 0; obstacleIndex < occupied.Count; obstacleIndex++)
            {
                var obstacle = occupied[obstacleIndex];
                Poll();
                if (obstacle.Matches(baseline))
                    continue;
                double a = (obstacle.Start - origin).Dot(u), b = (obstacle.End - origin).Dot(u);
                if (Max(a, b) <= lo - spacing + Tol || Min(a, b) >= hi + spacing - Tol)
                    continue;
                double c = (obstacle.Start - origin).Dot(n), d = (obstacle.End - origin).Dot(n);
                if (Max(c, d) <= Tol)
                    continue;
                depth = Min(depth, Min(c, d) - spacing);
                if (Abs(c - d) <= Tol && Min(c, d) > Tol && Min(a, b) <= hi && Max(a, b) >= lo)
                {
                    double distance = Min(c, d);
                    if (distance < facingDistance - Tol)
                    {
                        facingDistance = distance;
                        facingProgress = ranks == null ? double.NegativeInfinity : ranks[obstacleIndex];
                    }
                    else if (Abs(distance - facingDistance) <= Tol)
                        facingProgress = Max(facingProgress, ranks == null ? double.NegativeInfinity : ranks[obstacleIndex]);
                }
            }
            // In the preferred pass the later surrounding coil owns the pocket.
            // Null ranks enable the fallback pass after preferred insertions fail.
            if (facingDistance - spacing <= depth + Tol && facingProgress > progress + Tol)
                return 0;
            // A pocket can also end at the offset boundary rather than a pipe.
            return depth >= spacing - Tol ? depth : 0;
        }

        private List<Point2> CenterPath(Point2[] original, int index, Segment2 baseline, Point2 n,
            double[] depths, double scale)
        {
            var path = original.Take(index).ToList();
            bool changed = false;
            double pitch = baseline.Length / (2 * depths.Length + 1);
            for (int i = 0; i < depths.Length; i++)
            {
                if (depths[i] < spacing - Tol)
                    continue;
                double depth = depths[i] * scale;
                if (depth < Max(spacing, minimum) - Tol)
                    return null;
                var a = baseline.Start + baseline.Unit * ((2 * i + 1) * pitch);
                var b = a + baseline.Unit * pitch;
                path.Add(a);
                path.Add(a + n * depth);
                path.Add(b + n * depth);
                path.Add(b);
                changed = true;
            }
            path.AddRange(original.Skip(index));
            return changed ? SimplifyCollinear(path) : null;
        }
    }
}
