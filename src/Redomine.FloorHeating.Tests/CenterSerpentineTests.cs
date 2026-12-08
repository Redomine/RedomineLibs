using System;
using System.Diagnostics;
using System.Linq;
using Xunit;

namespace Redomine.FloorHeating.Tests
{
    public class CenterSerpentineTests
    {
        private static Point2 P(double x, double y) => new Point2(x, y);
        private static SpiralRequest Request(double limit = 100000) => new SpiralRequest
        {
            Polygon = new[] { P(0, 0), P(4200, 0), P(4200, 3000), P(0, 3000) },
            RightStart = P(2050, 100), LeftStart = P(1850, 100), EntryDirection = P(0, 1),
            SpacingMm = 200, OffsetMm = 200, MaximumLengthMm = limit
        };

        private static SpiralRoute Channel(double step, bool mirror = false, bool narrow = false)
        {
            Point2 At(double x, double y) => P(x * step, mirror ? (15 - y) * step : y * step);
            var r = narrow ? new[] { At(3, 3), At(19, 3) }
                           : new[] { At(3, 3), At(19, 3), At(19, 9) };
            var l = new[] { At(3, narrow ? 4 : 10), At(19, narrow ? 4 : 10) };
            var bridge = new Segment2(r.Last(), l.Last());
            double length = Geometry.Segments(r).Concat(Geometry.Segments(l)).Sum(s => s.Length) + bridge.Length;
            return new SpiralRoute
            {
                Right = r, Left = l, Bridge = bridge, Connected = true, LengthMm = length, FullLengthMm = length,
                Coverage = new AreaCoverage { WorkingAreaMm2 = 3800 * 2600,
                    CoveredAreaMm2 = length * step - (narrow ? .25 : .5) * step * step },
                Journal = Array.Empty<SpiralEvent>()
            };
        }

        [Theory]
        [InlineData(100, false)]
        [InlineData(200, false)]
        [InlineData(200, true)]
        public void FillsInternalChannelWithoutMovingItsEndpoints(double step, bool mirror)
        {
            var request = Request();
            double scale = step / request.SpacingMm;
            request.Polygon = request.Polygon.Select(p => p * scale).ToArray();
            request.RightStart *= scale;
            request.LeftStart *= scale;
            request.OffsetMm *= scale;
            request.SpacingMm = step;
            var search = new Search(request);
            search.Calculate(Stopwatch.StartNew(), null, null);
            var route = Channel(step, mirror);
            var r = route.Right; var l = route.Left; var bridge = route.Bridge;
            double area = route.Coverage.CoveredAreaMm2;
            search.FillCenter(route);
            Assert.Contains(route.Journal, e => e.Action == "center_serpentine_filled");
            Assert.True(route.Coverage.CoveredAreaMm2 > area);
            Assert.Equal(r.First(), route.Right.First());
            Assert.Equal(r.Last(), route.Right.Last());
            Assert.Equal(l.First(), route.Left.First());
            Assert.Equal(l.Last(), route.Left.Last());
            Assert.Equal(bridge, route.Bridge);
            Assert.True(route.Connected);
            Assert.InRange(route.LengthMm, 0, request.MaximumLengthMm);
            foreach (var path in new[] { route.Right, route.Left })
            {
                var segments = Geometry.Segments(path).ToArray();
                Assert.All(segments, s => Assert.True(Geometry.SegmentInside(s, Geometry.Offset(request.Polygon, request.OffsetMm))));
                for (int i = 0; i < segments.Length; i++)
                for (int j = i + 2; j < segments.Length; j++)
                    Assert.True(Geometry.Clearance(segments[i], segments[j]) >= step - Geometry.Tol);
            }
            foreach (var a in Geometry.Segments(route.Right))
            foreach (var b in Geometry.Segments(route.Left))
                Assert.True(Geometry.Clearance(a, b) >= step - Geometry.Tol);
        }

        [Fact]
        public void LeavesNarrowCenterUnchanged()
        {
            var request = Request();
            // Neither the pipe gap nor the boundary strips can fit a U bend.
            request.Polygon = new[] { P(300, 300), P(4100, 300), P(4100, 1100), P(300, 1100) };
            request.RightStart = P(2050, 400);
            request.LeftStart = P(1850, 400);
            var search = new Search(request);
            search.Calculate(Stopwatch.StartNew(), null, null);
            var route = Channel(200, narrow: true);
            var r = route.Right; var l = route.Left;
            search.FillCenter(route);
            Assert.Same(r, route.Right);
            Assert.Same(l, route.Left);
            Assert.Contains(route.Journal, e => e.Action == "center_serpentine_not_added");
            Assert.False(route.LengthLimitHit);
        }

        [Fact]
        public void LaterSurroundingBranchFillsThePocket()
        {
            var search = new Search(Request());
            search.Calculate(Stopwatch.StartNew(), null, null);
            var route = Channel(200);
            route.Left = new[] { P(600, 2800), P(3800, 2800), P(3800, 2400),
                P(600, 2400), P(600, 2000), P(3800, 2000) };
            route.LengthMm = route.FullLengthMm = Geometry.Segments(route.Right)
                .Concat(Geometry.Segments(route.Left)).Sum(s => s.Length) + route.Bridge.Value.Length;
            search.FillCenter(route);
            var fills = route.Journal.Where(e => e.Action == "center_serpentine_filled").ToArray();
            Assert.NotEmpty(fills);
            // Only the newly added points inside the original pocket count;
            // fills of unrelated strips along the walls are independent.
            var pocketFills = fills.Where(e => e.NewPath.Except(e.OldPath).Any(p =>
                p.X > 800 && p.X < 3600 && p.Y > 600 && p.Y < 2000)).ToArray();
            Assert.NotEmpty(pocketFills);
            Assert.All(pocketFills, e => Assert.Equal("left", e.Branch));
        }

        [Fact]
        public void EarlierBranchFillsPocketWhenLaterBranchIsBlockedByTheCorner()
        {
            var request = Request();
            request.Polygon = new[] { P(300, 300), P(4100, 300), P(4100, 2900), P(300, 2900) };
            request.RightStart = P(2050, 400);
            request.LeftStart = P(1850, 400);
            var search = new Search(request);
            search.Calculate(Stopwatch.StartNew(), null, null);
            var route = new SpiralRoute
            {
                Right = new[] { P(3000, 600), P(600, 600), P(600, 1350), P(1000, 1350), P(1000, 2600) },
                Left = new[] { P(3000, 800), P(1200, 800), P(1200, 2600) },
                Bridge = new Segment2(P(1000, 2600), P(1200, 2600)), Connected = true,
                Coverage = new AreaCoverage { WorkingAreaMm2 = 3800 * 2600 },
                Journal = Array.Empty<SpiralEvent>()
            };
            route.LengthMm = route.FullLengthMm = Geometry.Segments(route.Right)
                .Concat(Geometry.Segments(route.Left)).Sum(s => s.Length) + route.Bridge.Value.Length;
            var rightStart = route.Right.First();
            var leftStart = route.Left.First();
            search.FillCenter(route);
            Assert.Contains(route.Journal, e => e.Action == "center_serpentine_filled" &&
                e.Choice == "earlier_branch_best_coverage" && e.Branch == "right" &&
                e.NewPath.Except(e.OldPath).Any(p => p.X > 600 && p.X <= 1000 && p.Y > 800 && p.Y < 1200));
            Assert.Equal(rightStart, route.Right.First());
            Assert.Equal(leftStart, route.Left.First());
            Assert.True(route.Connected);
            Assert.InRange(route.LengthMm, 0, 100000);
        }

        [Fact]
        public void FillsSeveralSeparatedPockets()
        {
            var search = new Search(Request());
            search.Calculate(Stopwatch.StartNew(), null, null);
            var route = new SpiralRoute
            {
                Right = new[] { P(600, 600), P(3600, 600), P(3600, 2400), P(600, 2400) },
                Left = new[] { P(600, 1400), P(3200, 1400), P(3200, 2200), P(600, 2200) },
                Bridge = new Segment2(P(600, 2400), P(600, 2200)), Connected = true,
                Coverage = new AreaCoverage { WorkingAreaMm2 = 3800 * 2600 },
                Journal = Array.Empty<SpiralEvent>()
            };
            route.LengthMm = route.FullLengthMm = Geometry.Segments(route.Right)
                .Concat(Geometry.Segments(route.Left)).Sum(s => s.Length) + route.Bridge.Value.Length;
            search.FillCenter(route);
            var points = route.Right.Concat(route.Left).ToArray();
            Assert.Contains(points, p => p.X > 600 && p.X < 3200 && p.Y > 600 && p.Y < 1400);
            Assert.Contains(points, p => p.X > 600 && p.X < 3200 && p.Y > 1400 && p.Y < 2200);
            Assert.True(route.Journal.Count(e => e.Action == "center_serpentine_filled") >= 2);
            Assert.True(route.Connected);
            Assert.InRange(route.LengthMm, 0, 100000);
        }

        [Fact]
        public void LengthBudgetPreventsInsertionAndIsReported()
        {
            var route = Channel(200);
            var search = new Search(Request(route.LengthMm + 100));
            search.Calculate(Stopwatch.StartNew(), null, null);
            var r = route.Right; var l = route.Left;
            search.FillCenter(route);
            Assert.Same(r, route.Right);
            Assert.Same(l, route.Left);
            Assert.True(route.LengthLimitHit);
            Assert.Contains(route.Journal, e => e.Action == "length_limit_reached");
        }

        [Fact]
        public void DistributesTheRemainderAcrossEqualIntervalsAboveTheMinimumPitch()
        {
            var request = Request();
            request.Polygon = new[] { P(300, 300), P(4100, 300), P(4100, 1300), P(300, 1300) };
            request.RightStart = P(2050, 400);
            request.LeftStart = P(1850, 400);
            var search = new Search(request);
            search.Calculate(Stopwatch.StartNew(), null, null);
            var route = new SpiralRoute
            {
                Right = new[] { P(600, 600), P(3800, 600) },
                Left = new[] { P(600, 1000), P(3800, 1000) },
                Bridge = new Segment2(P(3800, 600), P(3800, 1000)), Connected = true,
                LengthMm = 6800, FullLengthMm = 6800,
                Coverage = new AreaCoverage { WorkingAreaMm2 = 3400 * 600, CoveredAreaMm2 = 1340000 },
                Journal = Array.Empty<SpiralEvent>()
            };
            search.FillCenter(route);
            var fill = Assert.Single(route.Journal, e => e.Action == "center_serpentine_filled");
            var positions = fill.NewPath.Select(p => p.X).Distinct().OrderBy(x => x).ToArray();
            Assert.True(positions.Length > 4);
            double pitch = (positions.Last() - positions.First()) / (positions.Length - 1);
            Assert.True(pitch > request.SpacingMm);
            for (int i = 1; i < positions.Length; i++)
                Assert.Equal(pitch, positions[i] - positions[i - 1], 6);
            Assert.True(route.Connected);
            Assert.InRange(route.LengthMm, 0, request.MaximumLengthMm);
        }

        [Fact]
        public void CentralPocketIsSelectedNearClosureAndExcludesOtherPocketsAndWalls()
        {
            var route = new SpiralRoute
            {
                Right = new[] { P(600, 400), P(1800, 400), P(1800, 1400), P(600, 1400), P(600, 400) },
                Left = new[] { P(2200, 400), P(3400, 400), P(3400, 1400), P(2200, 1400), P(2200, 400) },
                Bridge = new Segment2(P(600, 400), P(2200, 400))
            };
            var boundary = new[] { P(0, 0), P(4000, 0), P(4000, 2000), P(0, 2000) };
            foreach (bool rotated in new[] { false, true })
            {
                Point2 Transform(Point2 p) => rotated ? P(10000 - p.Y, -7000 + p.X) : p;
                var transformed = new SpiralRoute
                {
                    Right = route.Right.Select(Transform).ToArray(), Left = route.Left.Select(Transform).ToArray(),
                    Bridge = new Segment2(Transform(route.Bridge.Value.Start), Transform(route.Bridge.Value.End))
                };
                var pocket = new CentralVoid(transformed, boundary.Select(Transform).ToArray(), 200, () => { });
                Assert.True(pocket.Contains(Transform(P(1200, 900))));
                Assert.False(pocket.Contains(Transform(P(2800, 900))));
                Assert.False(pocket.Contains(Transform(P(200, 200))));
            }
        }

        [Theory]
        [InlineData("ignore", false)]
        [InlineData("all", true)]
        [InlineData("central", true)]
        public void ExplicitModeControlsTheOptionalStage(string mode, bool attemptsFill)
        {
            var request = Request();
            request.FillCenterWithSerpentine = true; // Explicit mode overrides legacy settings.
            request.VoidFillMode = mode;
            var route = SpiralSolver.Calculate(request);
            Assert.True(route.Connected);
            Assert.Equal(attemptsFill, route.Journal.Any(e => e.Action.StartsWith("center_serpentine")));
        }

        [Fact]
        public void UnknownVoidModeIsRejected()
        {
            var request = Request();
            request.VoidFillMode = "unknown";
            Assert.Throws<ArgumentException>(() => SpiralSolver.Calculate(request));
        }

        [Fact]
        public void OptionalStageRunsOnlyWhenRequested()
        {
            var request = Request();
            var plain = SpiralSolver.Calculate(request);
            Assert.DoesNotContain(plain.Journal, e => e.Action.StartsWith("center_serpentine"));
            request.FillCenterWithSerpentine = true;
            var filled = SpiralSolver.Calculate(request);
            Assert.True(filled.Connected);
            Assert.Contains(filled.Journal, e => e.Action.StartsWith("center_serpentine"));
            Assert.True(filled.Coverage.CoveredAreaMm2 >= plain.Coverage.CoveredAreaMm2);
        }
    }
}
