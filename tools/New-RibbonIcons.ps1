# Run from repository root. Rebuilds the RedomineLibs ribbon PNG assets.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$tab = Join-Path $PSScriptRoot '../RedomineLibs.extension/RedomineLibs.tab'
$symbols = @{
 'MCPBridge'='bridge'; 'Работа с семействами'='family'; 'Рабочие скрипты'='tools'; 'СПИС'='pipes'
 'Именовать вложения'='tag'; 'Сделать вложения необщими'='unlink'; 'ФОП_ВИС_Тип вложения'='load'
 'Подготовить вентустановки'='fan'; 'Перенос значений'='transfer'; 'Показать скрытые'='eye'
 'Путь до файла'='folder'; 'РН связей OV VK'='link'; 'Сопоставить РН'='match'; 'Шаблонные РН'='layers'
 'Магистраль'='main'; 'Ориентация'='compass'; 'Подготовить сводный отчет'='report'; 'Пучки труб'='pipes'
 'FloorHeatingTurnSandbox'='heat'; 'ParkingViewRange'='parking'; 'RVT в 2024'='upgrade'
}
function Line($x1,$y1,$x2,$y2,$pen=$p) { $g.DrawLine($pen,[single]$x1,[single]$y1,[single]$x2,[single]$y2) }
function Rect($x,$y,$w,$h,$pen=$p) { $g.DrawRectangle($pen,[single]$x,[single]$y,[single]$w,[single]$h) }
function Circle($x,$y,$w,$h,$pen=$p) { $g.DrawEllipse($pen,[single]$x,[single]$y,[single]$w,[single]$h) }
function Arrow($x,$y,$end,$pen=$a) { Line $x $y $end $y $pen; Line ($end-4) ($y-4) $end $y $pen; Line ($end-4) ($y+4) $end $y $pen }
function Cube { Rect 5 5 18 18; Rect 12 12 15 15 $a }
function Layers { foreach ($y in @(6,13,20)) { Line 4 $y 16 ($y+5); Line 16 ($y+5) 28 $y; Line 4 $y 16 ($y-4); Line 16 ($y-4) 28 $y } }
function Draw-Symbol($kind) {
 switch ($kind) {
  family { Cube }
  tag { Rect 4 5 15 20; Line 8 10 15 10; Line 8 15 13 15; Rect 15 18 13 9 $a; Circle 18 21 2 2 $a }
  unlink { Rect 3 4 13 13; Rect 18 16 11 12 $a; Line 8 23 14 17 $a; Line 9 18 14 23 $a }
  load { Rect 4 12 24 16; Line 16 3 16 21 $a; Line 11 16 16 21 $a; Line 21 16 16 21 $a }
  fan { Rect 3 3 26 26; Circle 13 13 6 6 $a; foreach ($angle in @(0,90,180,270)) { $g.TranslateTransform(16,16); $g.RotateTransform($angle); $g.DrawArc($a,0,-10,9,10,180,210); $g.ResetTransform(); $g.ScaleTransform(4,4) } }
  bridge { Rect 2 7 9 18; Rect 21 7 9 18; Line 11 13 21 13 $a; Line 11 20 21 20 $a; Circle 5 10 3 3; Circle 24 19 3 3 }
  tools { Rect 4 10 24 17; Rect 11 4 10 6; Line 4 17 28 17 $a; Line 14 15 18 15 $a }
  transfer { Rect 3 4 9 9; Rect 20 19 9 9; Arrow 4 17 27; Line 8 23 16 23; Line 16 23 16 27 }
  eye { $g.DrawArc($p,3,7,26,18,0,180); $g.DrawArc($p,3,7,26,18,180,180); Circle 11 11 10 10 $a; Line 16 1 16 4 $a; Line 3 4 6 7 $a; Line 26 7 29 4 $a }
  folder { Line 3 9 3 27; Line 3 27 27 27; Line 27 27 29 12; Line 29 12 3 12; Line 3 9 3 5; Line 3 5 12 5; Line 12 5 16 9; Line 16 9 26 9; Arrow 10 20 24 }
  link { Rect 3 3 12 12; Rect 18 18 11 11; Line 11 20 20 11 $a; Circle 9 14 9 9 $a; Circle 14 9 9 9 $a }
  match { Rect 3 3 8 26; Rect 21 3 8 26; Line 5 9 9 9; Line 23 9 27 9; Arrow 12 16 20; Line 5 23 9 23; Line 23 23 27 23 }
  layers { Layers }
  pipes { foreach ($y in @(7,16,25)) { Circle 3 ($y-3) 6 6 $a; Line 9 ($y-3) 27 ($y-3); Line 9 ($y+3) 27 ($y+3); $g.DrawArc($p,24,($y-3),6,6,-90,180) } }
  main { Line 3 13 29 13 $a; Line 3 19 29 19 $a; Line 10 13 10 4; Line 16 13 16 4; Line 20 19 20 28; Line 26 19 26 28 }
  compass { Circle 4 4 24 24; Line 16 1 16 6; Line 26 16 31 16; Line 16 26 16 31; Line 1 16 6 16; Line 10 22 15 10 $a; Line 15 10 23 7 $a; Line 23 7 19 20 $a; Line 19 20 10 22 $a }
  report { Rect 5 3 22 26; Line 9 9 23 9; Line 10 24 10 19 $a; Line 16 24 16 15 $a; Line 22 24 22 12 $a }
  heat { Line 4 28 4 4 $a; Line 4 4 28 4 $a; Line 28 4 28 25 $a; Line 28 25 10 25 $a; Line 10 25 10 10 $a; Line 10 10 22 10 $a; Line 22 10 22 19 $a; Line 22 19 16 19 $a; Line 16 19 16 15 $a }
  parking { Rect 4 3 24 26; Line 11 24 11 8 $a; Line 11 8 18 8 $a; $g.DrawArc($a,14,8,9,9,-90,180); Line 11 17 18 17 $a; Line 1 27 7 27; Line 25 27 31 27 }
  upgrade { Rect 4 4 16 24; Line 8 9 15 9; Line 8 14 15 14; Line 24 26 24 10 $a; Line 19 15 24 10 $a; Line 29 15 24 10 $a }
  default { throw "Unknown symbol: $kind" }
 }
}
$dirs = @(Get-ChildItem -LiteralPath $tab -Recurse -Directory | Where-Object { $_.Name -match '\.(pushbutton|pulldown)$' })
foreach ($dir in $dirs) {
 $name = $dir.Name -replace '\.(pushbutton|pulldown)$',''
 if (!$symbols.ContainsKey($name)) { throw "Missing icon: $name" }
 foreach ($dark in @($false,$true)) {
  $bitmap = New-Object Drawing.Bitmap(128,128)
  $g = [Drawing.Graphics]::FromImage($bitmap)
  $g.SmoothingMode = 'AntiAlias'
  $g.ScaleTransform(4,4)
  $base = if ($dark) { '#DDE8F2' } else { '#263C50' }
  $accent = if ($dark) { '#56D4D0' } else { '#008984' }
  $p = New-Object Drawing.Pen([Drawing.ColorTranslator]::FromHtml($base),1.8)
  $a = New-Object Drawing.Pen([Drawing.ColorTranslator]::FromHtml($accent),1.8)
  $p.LineJoin = $a.LineJoin = 'Round'
  Draw-Symbol $symbols[$name]
  $small = New-Object Drawing.Bitmap(32,32)
  $sg = [Drawing.Graphics]::FromImage($small)
  $sg.InterpolationMode = 'HighQualityBicubic'
  $sg.DrawImage($bitmap,0,0,32,32)
  $file = if ($dark) { 'icon.dark.png' } else { 'icon.png' }
  $small.Save((Join-Path $dir.FullName $file),[Drawing.Imaging.ImageFormat]::Png)
  $sg.Dispose(); $small.Dispose(); $p.Dispose(); $a.Dispose(); $g.Dispose(); $bitmap.Dispose()
 }
}
Write-Output "Generated light/dark icons for $($dirs.Count) ribbon bundles."
