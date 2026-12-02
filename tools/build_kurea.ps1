param([Parameter(Mandatory=$true)][string]$Game)
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$managed=(Resolve-Path (Join-Path $Game 'Kurea Struggle_Data/Managed')).Path
$build=Join-Path $root 'build/kurea-runtime'
New-Item -ItemType Directory -Force $build | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'vendor/kurea-runtime/Mono.Cecil.dll'),(Join-Path $root 'vendor/kurea-runtime/Mono.Cecil-LICENSE.txt') -Destination $build
$csc=Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$bridge=Join-Path $root 'plugin/KureaAudio/Bridge.cs'
$patcher=Join-Path $root 'plugin/KureaAudio/Patcher.cs'
$probe=Join-Path $root 'tools/KureaProbe.cs'
New-Item -ItemType Directory -Force (Join-Path $build smoke) | Out-Null
$refs=@("/reference:$managed\UnityEngine.CoreModule.dll","/reference:$managed\UnityEngine.AudioModule.dll","/reference:$managed\UnityEngine.SharedInternalsModule.dll","/reference:$managed\netstandard.dll")
& $csc /nologo /target:library /out:"$build\Dglab.Kurea.dll" @refs $bridge
if($LASTEXITCODE){exit $LASTEXITCODE}
& $csc /nologo /target:library /define:KUREA_SMOKE /out:"$build\smoke\Dglab.Kurea.dll" @refs $bridge $probe
if($LASTEXITCODE){exit $LASTEXITCODE}
& $csc /nologo /target:exe /out:"$build\KureaPatcher.exe" /reference:"$build\Mono.Cecil.dll" $patcher
exit $LASTEXITCODE
