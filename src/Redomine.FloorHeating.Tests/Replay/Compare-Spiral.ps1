[CmdletBinding(DefaultParameterSetName = 'Latest')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Latest')] [string] $JournalDirectory,
    [Parameter(ParameterSetName = 'Latest')] [ValidateRange(1, 2147483647)] [int] $Last = 1,
    [Parameter(Mandatory, ParameterSetName = 'Files')] [string[]] $Files,
    [string] $BeforeRef = 'HEAD',
    [string] $BeforeDll,
    [string] $AfterDll,
    [ValidateRange(1, 2147483647)] [int] $Repeats = 3,
    [switch] $TopProjection,
    [string] $EngineDirectory = (Join-Path $env:APPDATA 'pyRevit-Master\bin\engines\IPY2711PR'),
    [string] $PythonLibrary = 'C:\Python27\Lib'
)
$ErrorActionPreference = 'Stop'
$bundle = Join-Path $PSScriptRoot '..\..\..\RedomineLibs.extension\RedomineLibs.tab\Тесты.panel\FloorHeatingTurnSandbox.pushbutton'

function Read-GitAssembly([string] $revision) {
    $objectName = '{0}:./bin/Redomine.FloorHeating.dll' -f $revision
    $id = git -C $bundle rev-parse --verify --end-of-options $objectName
    if ($LASTEXITCODE -ne 0 -or $id -notmatch '^(?:[0-9a-f]{40}|[0-9a-f]{64})$') {
        throw "В ревизии $revision не найдена DLL улитки. Можно передать -BeforeDll."
    }
    # Windows PowerShell 5.1 decodes native pipeline output as text. Copy the blob as bytes.
    $info = [Diagnostics.ProcessStartInfo]::new('git', "cat-file blob $id")
    $info.WorkingDirectory = (Get-Item -LiteralPath $bundle).FullName
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $process = [Diagnostics.Process]::Start($info)
    $buffer = [IO.MemoryStream]::new()
    try {
        $process.StandardOutput.BaseStream.CopyTo($buffer)
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) { throw "Git не вернул DLL из ревизии $revision." }
        return ,$buffer.ToArray()
    } finally {
        $buffer.Dispose()
        $process.Dispose()
    }
}

if ($PSCmdlet.ParameterSetName -eq 'Latest') {
    $selected = @(Get-ChildItem -LiteralPath $JournalDirectory -File -Filter 'run-*.json' |
        Sort-Object @{Expression = 'LastWriteTimeUtc'; Descending = $true}, Name |
        Select-Object -First $Last -ExpandProperty FullName)
    if ($selected.Count -lt $Last) { throw "Запрошено журналов: $Last. Найдено: $($selected.Count)." }
} else {
    $selected = @(foreach ($file in $Files) { (Get-Item -LiteralPath $file).FullName })
    if ($selected.Count -eq 0) { throw 'Выберите хотя бы один JSON.' }
}
if (!$AfterDll) { $AfterDll = Join-Path $bundle 'bin\Redomine.FloorHeating.dll' }
if ($BeforeDll -and $PSBoundParameters.ContainsKey('BeforeRef')) { throw 'Выберите -BeforeRef или -BeforeDll.' }
if ($BeforeDll) {
    $before = [IO.File]::ReadAllBytes((Get-Item -LiteralPath $BeforeDll).FullName)
} else {
    $before = Read-GitAssembly $BeforeRef
}
$after = [IO.File]::ReadAllBytes((Get-Item -LiteralPath $AfterDll).FullName)

foreach ($name in 'pyRevitLabs.Microsoft.Scripting.Metadata', 'pyRevitLabs.Microsoft.Scripting',
        'pyRevitLabs.Microsoft.Dynamic', 'pyRevitLabs.IronPython', 'pyRevitLabs.IronPython.Modules') {
    [void][Reflection.Assembly]::LoadFrom((Join-Path $EngineDirectory "$name.dll"))
}
$engine = [IronPython.Hosting.Python]::CreateEngine()
$paths = [Collections.Generic.List[string]]::new()
foreach ($path in $engine.GetSearchPaths()) { $paths.Add($path) }
if (Test-Path -LiteralPath $PythonLibrary) { $paths.Add($PythonLibrary) }
$engine.SetSearchPaths($paths)
$scope = $engine.CreateScope()
$scope.SetVariable('before_bytes', $before)
$scope.SetVariable('after_bytes', $after)
$scope.SetVariable('journal_files', [string[]]$selected)
$scope.SetVariable('repeats', $Repeats)
$scope.SetVariable('show_projection', $TopProjection.IsPresent)
[void]$engine.ExecuteFile((Join-Path $PSScriptRoot 'compare_spiral.py'), $scope)
