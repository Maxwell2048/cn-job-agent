#Requires -Version 5.1
<#
  国内求职 Agent · 安装程序

  双击 install.bat 即可。按顺序完成：
    1. 检查 Windows、Python（3.11 及以上）和 Docker 桌面
    2. 建 Python 虚拟环境 .venv，安装依赖
    3. 生成 .env（随机数据库密码），建经历库文件夹 experiences\
    4. 起数据库容器（PostgreSQL + pgvector），升级库结构，导入校招资料
    5. 下载向量模型（约 470 MB，只需一次）
    6. 打开启动器；网页「设置」页带你选模型、放经历、设求职画像

  可以重复运行：已完成的步骤会跳过，不会覆盖 .env 和你的数据。

  参数（一般不用）：
    -ImportFrom <旧版本文件夹>  升级时从旧文件夹搬 .env、state\、experiences\、outputs\、profile.local.yaml
    -SkipDocker                 不碰 Docker 和数据库（之后由启动器完成）
    -SkipEmbedder               不下载向量模型（之后在「设置」页入库时下载）
    -NoLaunch                   装完不打开启动器
    -Unattended                 出错时不等待按键（自动化用）
#>
param(
    [string]$ImportFrom = '',
    [switch]$SkipDocker,
    [switch]$SkipEmbedder,
    [switch]$NoLaunch,
    [switch]$Unattended
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding -ArgumentList $false } catch { }
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Venv = Join-Path $Root '.venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$Agent = Join-Path $Venv 'Scripts\cn-agent.exe'
$EnvFile = Join-Path $Root '.env'
$Compose = Join-Path $Root 'compose.yaml'
$LogFile = Join-Path $Root 'state\install.log'
$Total = 6
$Warnings = New-Object System.Collections.Generic.List[string]

New-Item -ItemType Directory -Path (Split-Path -Parent $LogFile) -Force | Out-Null

function Write-Log([string]$Text) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Text
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
}
function Step([int]$N, [string]$Text) {
    Write-Host ''
    Write-Host ('[{0}/{1}] {2}' -f $N, $Total, $Text) -ForegroundColor Cyan
    Write-Log ('STEP {0}: {1}' -f $N, $Text)
}
function Ok([string]$Text) { Write-Host ('  √ ' + $Text) -ForegroundColor Green; Write-Log ('ok   ' + $Text) }
function Info([string]$Text) { Write-Host ('  · ' + $Text); Write-Log ('info ' + $Text) }
function Warn([string]$Text) {
    Write-Host ('  ! ' + $Text) -ForegroundColor Yellow
    Write-Log ('warn ' + $Text)
    $Warnings.Add($Text) | Out-Null
}
function Fail([string]$Text, [string]$Hint = '') {
    Write-Host ''
    Write-Host ('  × ' + $Text) -ForegroundColor Red
    if ($Hint) { Write-Host ('    ' + $Hint) -ForegroundColor Yellow }
    Write-Log ('FAIL ' + $Text + ' ' + $Hint)
    Write-Host ''
    Write-Host ('安装没有完成。修好上面的问题后重新运行 install.bat 即可，已完成的步骤会跳过。日志：' + $LogFile)
    if (-not $Unattended) { Read-Host '按回车键退出' | Out-Null }
    exit 1
}

# Run a native program, echo its output to the log, return the exit code.
function Invoke-Logged([string]$File, [string[]]$Arguments, [switch]$Show) {
    Write-Log ('run  ' + $File + ' ' + ($Arguments -join ' '))
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $File @Arguments 2>&1 | ForEach-Object {
            $text = [string]$_
            Add-Content -LiteralPath $LogFile -Value ('     ' + $text) -Encoding UTF8 -ErrorAction SilentlyContinue
            if ($Show) { Write-Host ('    ' + $text) -ForegroundColor DarkGray }
        }
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
}

function New-Secret([int]$Length = 24) {
    $chars = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'.ToCharArray()
    $bytes = New-Object byte[] $Length
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    return -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

function Find-Python {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in '3.12', '3.11', '3.13', '3.14') { $candidates += , @('py', "-$v") }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += , @('python') }
    foreach ($candidate in $candidates) {
        $exe = $candidate[0]
        $extra = @()
        if ($candidate.Count -gt 1) { $extra = $candidate[1..($candidate.Count - 1)] }
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            # Windows PowerShell 5.1 drops double quotes inside native arguments: the probe uses none.
            $out = & $exe @extra -c "import sys; print(sys.version_info[0], sys.version_info[1], sys.executable, sep='|')" 2>$null
        } catch { $out = $null } finally { $ErrorActionPreference = $previous }
        if ($LASTEXITCODE -eq 0 -and $out) {
            $parts = ([string]($out | Select-Object -First 1)).Trim().Split('|')
            # The Microsoft Store placeholder prints nothing; real installs report 3|x|path.
            if ($parts.Count -eq 3 -and [int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11) {
                return @{ Version = ('{0}.{1}' -f $parts[0], $parts[1]); Exe = $parts[2] }
            }
        }
    }
    return $null
}

function Find-DockerDesktop {
    foreach ($candidate in @(
            (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'),
            (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'))) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) { return $candidate }
    }
    return $null
}

function Test-DockerEngine {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & docker info --format '{{.ServerVersion}}' 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) }
    catch { return $false } finally { $ErrorActionPreference = $previous }
}

$version = 'dev'
$match = Select-String -LiteralPath (Join-Path $Root 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
if ($match) { $version = $match.Matches[0].Groups[1].Value }

Write-Host ''
Write-Host ('  国内求职 Agent  v{0}  安装程序' -f $version) -ForegroundColor White
Write-Host ('  安装位置：' + $Root)
Write-Log ('===== install v{0} in {1}' -f $version, $Root)

# Files from a downloaded zip carry the "from the internet" mark; clear it so scripts run quietly.
Get-ChildItem -LiteralPath $Root -Recurse -File -Include *.ps1, *.bat, *.cmd -ErrorAction SilentlyContinue |
    Unblock-File -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 1. prerequisites
Step 1 '检查系统环境'
if ($Root -match '[^\x00-\x7F]') {
    Warn '安装路径里有中文或其他非英文字符。大多数情况没问题；如果后面出错，换一个纯英文路径（例如 D:\cn-job-agent）。'
}
$os = [Environment]::OSVersion.Version
if ($os.Major -lt 10) { Fail '需要 Windows 10 或 11。' }
Ok ('Windows {0}.{1}，PowerShell {2}' -f $os.Major, $os.Build, $PSVersionTable.PSVersion)

$python = Find-Python
if (-not $python) {
    Fail '没有找到 Python 3.11 或更高版本。' '安装 Python 3.12（勾选 Add python.exe to PATH）：在 PowerShell 运行  winget install Python.Python.3.12  或到 https://www.python.org/downloads/ 下载。'
}
Ok ('Python {0}：{1}' -f $python.Version, $python.Exe)

$dockerCli = [bool](Get-Command docker -ErrorAction SilentlyContinue)
if ($SkipDocker) {
    Info '按参数跳过 Docker 检查。'
} elseif (-not $dockerCli) {
    Fail '没有找到 Docker。数据库（PostgreSQL + pgvector）在 Docker 里运行。' '安装 Docker Desktop：winget install Docker.DockerDesktop  或到 https://www.docker.com/products/docker-desktop/ 下载，装好后重启电脑再运行 install.bat。'
} else {
    Ok 'Docker 已安装'
}

$free = (Get-PSDrive -Name ($Root.Substring(0, 1)) -ErrorAction SilentlyContinue).Free
if ($free -and $free -lt 5GB) { Warn ('所在磁盘剩余 {0:N1} GB，安装依赖和模型大约需要 4 GB。' -f ($free / 1GB)) }

# ---------------------------------------------------------------- 2. Python environment
Step 2 '准备 Python 虚拟环境并安装依赖（第一次要几分钟）'
if (Test-Path -LiteralPath $VenvPython) {
    Ok '虚拟环境已存在：.venv'
} else {
    if ((Invoke-Logged $python.Exe @('-m', 'venv', $Venv)) -ne 0) { Fail '创建虚拟环境失败。' ('详见 ' + $LogFile) }
    Ok '已创建虚拟环境：.venv'
}
if ((Invoke-Logged $VenvPython @('-m', 'pip', 'install', '--upgrade', 'pip', '--disable-pip-version-check', '-q')) -ne 0) {
    Warn 'pip 升级失败，继续用现有版本。'
}
Info '安装依赖（含 PyTorch CPU 版和向量模型运行库）……'
$code = Invoke-Logged $VenvPython @('-m', 'pip', 'install', '-e', $Root, '--disable-pip-version-check', '--progress-bar', 'off') -Show
if ($code -ne 0) {
    Fail '依赖安装失败。' ('多半是网络问题：可以换国内镜像后重试，例如在 PowerShell 运行  $env:PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"  再运行 install.ps1。日志：' + $LogFile)
}
Ok '依赖已安装'

# ---------------------------------------------------------------- 3. configuration and folders
Step 3 '生成配置和文件夹'
if ($ImportFrom) {
    $from = (Resolve-Path -LiteralPath $ImportFrom -ErrorAction SilentlyContinue)
    if (-not $from) { Fail ('找不到旧版本文件夹：' + $ImportFrom) }
    foreach ($item in '.env', 'profile.local.yaml', 'state', 'experiences', 'outputs') {
        $source = Join-Path $from $item
        $target = Join-Path $Root $item
        if (-not (Test-Path -LiteralPath $source)) { continue }
        if ((Test-Path -LiteralPath $target) -and $item -ne 'state') { Info ("已存在，不覆盖：$item"); continue }
        Copy-Item -LiteralPath $source -Destination $Root -Recurse -Force
        Ok ("已从旧版本搬来：$item")
    }
}

if (Test-Path -LiteralPath $EnvFile) {
    Ok '.env 已存在，保持不变'
} else {
    $secret = New-Secret
    $vendored = Test-Path -LiteralPath (Join-Path $Root 'vendor\job_rag\search_experience.py')
    $lines = Get-Content -LiteralPath (Join-Path $Root '.env.example') -Encoding UTF8
    $out = foreach ($line in $lines) {
        if ($line -match '^POSTGRES_PASSWORD=') { "POSTGRES_PASSWORD=$secret" }
        elseif ($line -match '^CN_DATABASE_URL=') { "CN_DATABASE_URL=postgresql+psycopg://cn_agent:$secret@127.0.0.1:5433/cn_job_agent" }
        elseif ($line -match '^CN_JOB_RAG_HOME=' -and $vendored) { '# CN_JOB_RAG_HOME=  (release 自带 vendor\job_rag，不用设置)' }
        else { $line }
    }
    $utf8 = New-Object System.Text.UTF8Encoding -ArgumentList $false
    [System.IO.File]::WriteAllLines($EnvFile, [string[]]$out, $utf8)
    Ok '已生成 .env（数据库密码随机生成，只保存在本机）'
}

$experiences = Join-Path $Root 'experiences'
if (-not (Test-Path -LiteralPath $experiences)) {
    New-Item -ItemType Directory -Path $experiences | Out-Null
    $template = Join-Path $Root 'vendor\job_rag\project_template.md'
    $guide = @(
        '把你的项目、实习、课程作业写成 Markdown 文件（.md）放在这个文件夹，一个项目一个文件。',
        '写法参考同目录的 写法模板.txt，以及 demo\experiences\ 里的虚构示例。',
        '放好后在网页「设置」页点「重新入库」。这个文件夹只在你的电脑上，不会上传。'
    )
    $utf8 = New-Object System.Text.UTF8Encoding -ArgumentList $true
    [System.IO.File]::WriteAllLines((Join-Path $experiences '说明.txt'), [string[]]$guide, $utf8)
    if (Test-Path -LiteralPath $template) { Copy-Item -LiteralPath $template -Destination (Join-Path $experiences '写法模板.txt') }
    Ok '已建经历库文件夹：experiences\'
} else {
    Ok ('经历库文件夹已存在：experiences\（{0} 个 .md 文件）' -f @(Get-ChildItem -LiteralPath $experiences -Filter *.md).Count)
}

# ---------------------------------------------------------------- 4. database
Step 4 '启动数据库并初始化'
if ($SkipDocker) {
    Info '按参数跳过：启动器第一次启动时会建库。'
} else {
    if (-not (Test-DockerEngine)) {
        $desktop = Find-DockerDesktop
        if (-not $desktop) { Fail 'Docker 没在运行，也没找到 Docker Desktop。' '先启动 Docker Desktop，再运行 install.bat。' }
        Info '启动 Docker Desktop（最多等 3 分钟）……'
        Start-Process -FilePath $desktop
        $ready = $false
        for ($i = 0; $i -lt 90; $i++) {
            Start-Sleep -Seconds 2
            if (Test-DockerEngine) { $ready = $true; break }
        }
        if (-not $ready) { Fail 'Docker 3 分钟内没有就绪。' '第一次启动 Docker Desktop 可能要先接受条款或重启电脑。就绪后再运行 install.bat。' }
    }
    Ok 'Docker 引擎运行中'
    Info '拉取并启动数据库容器（第一次约 150 MB）……'
    if ((Invoke-Logged 'docker' @('compose', '-f', $Compose, '--env-file', $EnvFile, 'up', '-d', 'db') -Show) -ne 0) {
        Fail '数据库容器启动失败。' ('5433 端口被占用时，关掉占用它的程序再试。日志：' + $LogFile)
    }
    $healthy = $false
    for ($i = 0; $i -lt 60; $i++) {
        $id = (& docker compose -f $Compose ps -q db 2>$null | Select-Object -First 1)
        if ($id) {
            $state = (& docker inspect -f '{{.State.Health.Status}}' $id 2>$null | Select-Object -First 1)
            if ($state -eq 'healthy') { $healthy = $true; break }
        }
        Start-Sleep -Seconds 2
    }
    if (-not $healthy) { Fail '数据库 2 分钟内没有就绪。' '在 Docker Desktop 里看 cn_job_agent 的 db 容器日志。' }
    Ok '数据库已就绪（127.0.0.1:5433，只对本机开放）'
    Push-Location -LiteralPath $Root
    try {
        if ((Invoke-Logged $Agent @('db', 'upgrade')) -ne 0) {
            Fail '数据库结构升级失败。' ('如果你改过 .env 的密码而数据库是旧的，请改回原密码。日志：' + $LogFile)
        }
        Ok '数据库结构已是最新'
        if ((Invoke-Logged $Agent @('seed')) -ne 0) { Warn '导入校招资料失败，可以稍后在「设置」页重试。' }
        else { Ok '已导入校招企业资料' }
    } finally { Pop-Location }
}

# ---------------------------------------------------------------- 5. embedding model
Step 5 '准备向量模型'
if ($SkipEmbedder) {
    Info '按参数跳过：第一次入库经历时会下载。'
} else {
    Push-Location -LiteralPath $Root
    $env:CN_OFFLINE = '0'
    try {
        if ((Invoke-Logged $Agent @('embedder') -Show) -ne 0) {
            Warn '向量模型下载失败（网络问题时常见）。可以稍后在「设置」页点「重新入库」重试；国内网络可先设置 HF_ENDPOINT=https://hf-mirror.com。'
        } else { Ok '向量模型已就绪' }
    } finally {
        Remove-Item Env:\CN_OFFLINE -ErrorAction SilentlyContinue
        Pop-Location
    }
}

# ---------------------------------------------------------------- 6. finish
Step 6 '完成'
Push-Location -LiteralPath $Root
try {
    if ((Invoke-Logged $Agent @('--help')) -ne 0) { Fail '安装后自检失败：cn-agent 无法运行。' ('日志：' + $LogFile) }
} finally { Pop-Location }
Ok ('安装完成：v' + $version)
foreach ($w in $Warnings) { Write-Host ('  ! ' + $w) -ForegroundColor Yellow }
Write-Host ''
Write-Host '  以后双击 launcher.bat（或桌面的「国内求职 Agent」快捷方式）启动。' -ForegroundColor White
Write-Host '  第一次打开网页后到「设置」页：选本机模型或填云端 API、放入经历、设求职画像。'
Write-Log '===== install finished'

if (-not $NoLaunch) {
    Start-Process -FilePath (Join-Path $Root 'launcher.bat') -WorkingDirectory $Root
}
if (-not $Unattended) { Read-Host '按回车键关闭这个窗口' | Out-Null }
exit 0
