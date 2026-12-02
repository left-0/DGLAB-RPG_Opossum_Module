param([Parameter(Mandatory=$true)][string]$Game)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$candidates = @(Get-ChildItem -LiteralPath $Game -Directory -Filter '*_Data' |
    Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'Managed/UnityEngine.AudioModule.dll') })
if($candidates.Count -ne 1) { throw 'Cannot locate a unique Unity Mono data directory.' }
$managed = (Resolve-Path -LiteralPath (Join-Path $candidates[0].FullName 'Managed')).Path
$single = $candidates[0].Name -eq 'Single By Choice_Data'
$build = Join-Path $root 'build/unity-runtime'
$smoke = Join-Path $root $(if($single){ 'build/single-smoke' }else{ 'build/unity-smoke' })
foreach ($folder in $build,$smoke) { [void][IO.Directory]::CreateDirectory($folder) }
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$bridge = Join-Path $root 'plugin/KureaAudio/Bridge.cs'
$patcher = Join-Path $root 'plugin/UnityAudio/Patcher.cs'
$cecil = Join-Path $root 'vendor/kurea-runtime/Mono.Cecil.dll'
$refs = @('UnityEngine.CoreModule.dll','UnityEngine.AudioModule.dll','UnityEngine.SharedInternalsModule.dll','netstandard.dll') |
        ForEach-Object { '/reference:'+(Join-Path $managed $_) }
& $compiler /nologo /target:library /define:UNITY_MONO "/out:$build\Dglab.UnityAudio.dll" @refs $bridge
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$testDefine = if($single){ '/define:UNITY_MONO,SINGLE_SMOKE' }else{ '/define:UNITY_MONO,MG_SMOKE' }
$probe = if($single){ 'tools/SingleProbe.cs' }else{ 'tools/MgProbe.cs' }
& $compiler /nologo /target:library $testDefine "/out:$smoke\Dglab.UnityAudio.dll" @refs $bridge (Join-Path $root $probe)
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $compiler /nologo /target:exe "/out:$build\UnityAudioPatcher.exe" "/reference:$cecil" $patcher
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item -LiteralPath $cecil,(Join-Path (Split-Path $cecil) 'Mono.Cecil-LICENSE.txt') -Destination $build
