# Stage a trimmed Celesta payload into installer\Celesta for NSIS.
# Layout: Celesta.exe next to a browser\ directory holding the gecko runtime.
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root 'gecko\obj-ff\dist\bin'
$stage = Join-Path $PSScriptRoot 'Celesta'
$appDir = Join-Path $stage 'browser'

if (-not (Test-Path $dist)) { throw "no build output at $dist" }
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $appDir | Out-Null

Write-Host "copying browser runtime ..."
Copy-Item "$dist\*" $appDir -Recurse -Force

# development leftovers that must never ship
$dropDirs = @('profile-celesta', 'profile-umbra', 'profile', 'uninstall', 'desktop-launcher', 'sdk', 'include', 'idlc', 'python')
foreach ($d in Get-ChildItem $appDir -Directory) {
  if ($dropDirs -contains $d.Name) { Remove-Item $d.FullName -Recurse -Force; Write-Host "  - $($d.Name)/" }
}

# crash reporting, updates, dev shell
$dropFiles = @(
  'crashreporter.exe', 'crashreporter.ini', 'crashreporter.exe.manifest',
  'minidump-analyzer.exe', 'pingsender.exe', 'updater.exe', 'updater.ini',
  'update-settings.ini', 'js.exe', 'xpcshell.exe', 'ssltunnel.exe',
  'default-browser-agent.exe', 'notification_helper.exe'
)
foreach ($f in $dropFiles) {
  $p = Join-Path $appDir $f
  if (Test-Path $p) { Remove-Item $p -Force; Write-Host "  - $f" }
}

Get-ChildItem $appDir -Recurse -File -Include *.pdb,*.map,*.chk,*.log | Remove-Item -Force

Copy-Item (Join-Path $root 'Celesta.exe') $stage -Force

# A new build ID for every package. Profiles keep compiled copies of the browser's
# scripts until the ID changes, and a rebuild of scripts alone does not change it:
# old copies would run against the new files. The same length, so patched in place.
$latin1 = [Text.Encoding]::GetEncoding(28591)
$ini = Join-Path $appDir 'application.ini'
$oldId = [regex]::Match([IO.File]::ReadAllText($ini), 'BuildID=(\d{14})').Groups[1].Value
$newId = Get-Date -Format 'yyyyMMddHHmmss'
foreach ($f in 'celesta.exe', 'xul.dll', 'application.ini', 'platform.ini') {
  $p = Join-Path $appDir $f
  $text = $latin1.GetString([IO.File]::ReadAllBytes($p))
  if (-not $oldId -or -not $text.Contains($oldId)) { throw "no build ID in $f" }
  [IO.File]::WriteAllBytes($p, $latin1.GetBytes($text.Replace($oldId, $newId)))
}
Write-Host "build ID $oldId -> $newId"

$size = (Get-ChildItem $stage -Recurse -File | Measure-Object Length -Sum)
Write-Host ("staged {0:N0} files, {1:N0} MB -> {2}" -f $size.Count, ($size.Sum / 1MB), $stage)
