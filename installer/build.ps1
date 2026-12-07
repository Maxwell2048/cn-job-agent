# Build the Windows installer: dist\cn-job-agent-<version>-setup.exe
#
#   pwsh installer\build.ps1 -Core <job-application-assistant checkout>
#
# Needs: Node (to build the web UI), MSVC (cl/rc on PATH, e.g. a Developer PowerShell) for
# CNJobAgent.exe, Inno Setup 6 (ISCC.exe) and network access. Produces a self-contained program:
# Python 3.12 with every dependency, PostgreSQL 16 + pgvector from conda-forge, the E5 embedding
# model and the built web UI. Before packaging it initialises a throwaway database in the build
# folder, starts the web server and checks /api/setup, then deletes that test data.
param(
    [Parameter(Mandatory)] [string]$Core,
    [string]$Out = '',
    [switch]$SkipSmoke
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Repo = Split-Path -Parent $PSScriptRoot
if (-not $Out) { $Out = Join-Path $Repo 'dist' }
$Build = Join-Path $Repo 'build'
$App = Join-Path $Build 'app'
$Runtime = Join-Path $App 'runtime'
$Py = Join-Path $Runtime 'python.exe'
$Version = (Select-String -Path (Join-Path $Repo 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Check($code, $what) { if ($code -ne 0) { throw "$what failed (exit $code)" } }

Step "cn-job-agent $Version"
if (Test-Path $Build) { Remove-Item $Build -Recurse -Force }
New-Item -ItemType Directory -Path $App, $Out -Force | Out-Null

Step 'Program files'
$include = @('src', 'migrations', 'data', 'demo\experiences', 'examples', 'alembic.ini', 'pyproject.toml',
             'LICENSE', 'README.md', 'CHANGELOG.md', '.env.example', 'profile.example.yaml')
$tracked = git -C $Repo ls-files
foreach ($rel in $tracked) {
    $win = $rel -replace '/', '\'
    if (-not ($include | Where-Object { $win -eq $_ -or $win.StartsWith("$_\") })) { continue }
    if ($win -like 'src\cn_job_agent\normalize.py') { continue }
    $target = Join-Path $App $win
    New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
    Copy-Item (Join-Path $Repo $win) $target
}
Copy-Item (Join-Path $PSScriptRoot 'app.ico') $App

Step 'Web UI'
Push-Location (Join-Path $Repo 'frontend')
try {
    if (-not (Test-Path node_modules)) { npm ci --no-fund --no-audit; Check $LASTEXITCODE 'npm ci' }
    npm run build; Check $LASTEXITCODE 'npm run build'
} finally { Pop-Location }
Copy-Item (Join-Path $Repo 'frontend\dist') (Join-Path $App 'frontend\dist') -Recurse

Step 'RAG core (job-application-assistant, MIT)'
$vendor = Join-Path $App 'vendor\job_rag'
New-Item -ItemType Directory -Path $vendor -Force | Out-Null
Get-ChildItem $Core -Filter *.py -File | Copy-Item -Destination $vendor
foreach ($extra in 'LICENSE', 'config.local.example.json', 'project_template.md') {
    if (Test-Path (Join-Path $Core $extra)) { Copy-Item (Join-Path $Core $extra) $vendor }
}
$commit = git -C $Core rev-parse HEAD
"RAG core vendored from https://github.com/Maxwell2048/job-application-assistant at $commit (MIT License, see LICENSE)." |
    Set-Content (Join-Path $vendor 'SOURCE.txt') -Encoding utf8

Step 'Python 3.12 + PostgreSQL 16 + pgvector (conda-forge)'
$mamba = Join-Path $Build 'micromamba.exe'
Invoke-WebRequest 'https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-win-64' -OutFile $mamba
$env:MAMBA_ROOT_PREFIX = Join-Path $Build 'mamba'
& $mamba create -y -q -p $Runtime -c conda-forge --override-channels python=3.12 'postgresql=16' pgvector
Check $LASTEXITCODE 'micromamba create'
$env:PATH = "$Runtime;$Runtime\Library\bin;$Runtime\Scripts;$env:PATH"

Step 'Python packages (PyTorch CPU build, then the project dependencies)'
& $Py -m pip install --no-cache-dir --disable-pip-version-check -q torch --index-url https://download.pytorch.org/whl/cpu
Check $LASTEXITCODE 'pip install torch'
& $Py -m pip install --no-cache-dir --disable-pip-version-check -q $Repo
Check $LASTEXITCODE 'pip install project'
# The program runs from {app}\src (it keeps its data next to itself); drop the installed copy.
& $Py -m pip uninstall -y -q cn-job-agent
Check $LASTEXITCODE 'pip uninstall'
$site = Join-Path $Runtime 'Lib\site-packages'
'import os, sys; sys.path.insert(0, os.path.normpath(os.path.join(sys.prefix, os.pardir, "src")))' |
    Set-Content (Join-Path $site 'cn_job_agent.pth') -Encoding ascii
@'
@echo off
rem Command line for the installed version: cn-agent.cmd doctor, cn-agent.cmd bundle status, ...
set "PATH=%~dp0;%~dp0Library\bin;%~dp0Scripts;%PATH%"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
"%~dp0python.exe" -m cn_job_agent %*
'@ | Set-Content (Join-Path $Runtime 'cn-agent.cmd') -Encoding ascii
# Not needed at run time: headers, import libraries, conda's package cache, test suites.
foreach ($p in 'Library\include', 'include', 'pkgs', 'Lib\site-packages\torch\include', 'Lib\test') {
    $full = Join-Path $Runtime $p
    if (Test-Path $full) { Remove-Item $full -Recurse -Force }
}
Get-ChildItem (Join-Path $site 'torch\lib') -Filter *.lib -ErrorAction SilentlyContinue | Remove-Item -Force

Step 'Embedding model'
$model = & $Py -c "import sys; sys.path.insert(0, r'$vendor'); import search_experience as s; print(s.MODEL)"
Check $LASTEXITCODE 'read model name'
$hub = Join-Path $App 'models\hub'
& $Py -c "from huggingface_hub import snapshot_download as d; d('$model', cache_dir=r'$hub', allow_patterns=['*.json','*.safetensors','*.txt','sentencepiece.bpe.model','1_Pooling/*'])"
Check $LASTEXITCODE 'model download'

Step 'CNJobAgent.exe'
$exeSrc = Join-Path $Build 'exe'
New-Item -ItemType Directory -Path $exeSrc -Force | Out-Null
Copy-Item (Join-Path $PSScriptRoot 'launcher.c'), (Join-Path $PSScriptRoot 'launcher.rc'), (Join-Path $PSScriptRoot 'app.ico') $exeSrc
$num = ($Version.Split('.') + @('0', '0', '0'))[0..3] -join ','
Push-Location $exeSrc
try {
    "#define APP_VERSION_NUM $num`r`n#define APP_VERSION_STR `"$Version`"`r`n" | Set-Content version.h -Encoding ascii -NoNewline
    rc /nologo launcher.rc; Check $LASTEXITCODE 'rc'
    cl /nologo /O2 /W3 launcher.c launcher.res /link /SUBSYSTEM:WINDOWS user32.lib /OUT:CNJobAgent.exe
    Check $LASTEXITCODE 'cl'
} finally { Pop-Location }
Copy-Item (Join-Path $exeSrc 'CNJobAgent.exe') $App

if (-not $SkipSmoke) {
    Step 'Smoke test: built-in database, schema, seed, web server'
    $cmd = Join-Path $Runtime 'cn-agent.cmd'
    & $cmd bundle init
    if ($LASTEXITCODE) {
        Get-ChildItem (Join-Path $App 'state') -Filter *.log | ForEach-Object { "----- $($_.Name)"; Get-Content $_.FullName -Tail 40 }
        throw 'bundle init failed'
    }
    $server = Start-Process -FilePath $cmd -ArgumentList 'serve', '--port', '8199' -WorkingDirectory $App -PassThru -WindowStyle Hidden
    try {
        $setup = $null
        for ($i = 0; $i -lt 120 -and -not $setup; $i++) {
            Start-Sleep -Seconds 2
            try { $setup = Invoke-RestMethod http://127.0.0.1:8199/api/setup -TimeoutSec 30 } catch { }
        }
        if (-not $setup) { throw 'web server did not answer' }
        $setup.checks.PSObject.Properties | ForEach-Object { '{0,-12} {1,-5} {2}' -f $_.Name, $_.Value.ok, $_.Value.detail }
        foreach ($name in 'database', 'rag_core', 'embedder', 'seed') {
            if (-not $setup.checks.$name.ok) { throw "setup check '$name' failed: $($setup.checks.$name.detail)" }
        }
        if ($setup.version -ne $Version) { throw "version $($setup.version) != $Version" }
        $page = Invoke-WebRequest http://127.0.0.1:8199/setup -UseBasicParsing
        if ($page.Content -notmatch '<div id="root">') { throw 'web UI not served' }
    } finally {
        & $cmd bundle stop
        Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*8199*' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 2
    }
    # The smoke test's data must never ship.
    foreach ($p in 'pgdata', '.env', 'state', 'experiences', 'outputs') {
        $full = Join-Path $App $p
        if (Test-Path $full) { Remove-Item $full -Recurse -Force }
    }
    Get-ChildItem $App -Recurse -Directory -Filter __pycache__ | Where-Object { $_.FullName -like "$App\src*" } |
        Remove-Item -Recurse -Force
}

Step 'Installer'
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 (ISCC.exe) not found' }
$isl = Join-Path $PSScriptRoot 'ChineseSimplified.isl'
if (-not (Test-Path $isl)) {
    $shipped = Join-Path (Split-Path $iscc) 'Languages\ChineseSimplified.isl'
    if (Test-Path $shipped) { Copy-Item $shipped $isl }
    else { Invoke-WebRequest 'https://raw.githubusercontent.com/jrsoftware/issrc/main/Files/Languages/ChineseSimplified.isl' -OutFile $isl }
}
& $iscc /Q "/DAppVersion=$Version" "/DSrc=$App" "/O$Out" (Join-Path $PSScriptRoot 'cn-job-agent.iss')
Check $LASTEXITCODE 'ISCC'
$setupExe = Join-Path $Out "cn-job-agent-$Version-setup.exe"
$hash = (Get-FileHash $setupExe -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path $setupExe -Leaf)" | Set-Content "$setupExe.sha256" -Encoding ascii
'{0}  {1:N0} MB' -f $setupExe, ((Get-Item $setupExe).Length / 1MB)
