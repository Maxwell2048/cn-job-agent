#Requires -Version 5.1
<#
  国内求职 Agent · 启动器

  双击 launcher.bat 或不带参数运行本脚本，出现图形窗口：
  检查环境 → 启动 Docker → 起数据库 → 升级库结构 → 后台跑网页服务 → 打开浏览器。
  关掉窗口不影响已在运行的服务；「停止服务」只停网页服务，数据库保持运行。

  命令行用法（无界面，供排查和自动化）：
    powershell -ExecutionPolicy Bypass -File launcher.ps1 -Check
        只做环境自检，打印结果后退出。
    powershell -ExecutionPolicy Bypass -File launcher.ps1 -AutoStart [-AutoStop]
        无界面启动整套服务；加上 -AutoStop 启动成功后立即停止，用于验证流程；
        加上 -Open 启动后打开浏览器（start.bat 就是这样用的）。
#>
param(
    [switch]$Check,
    [switch]$AutoStart,
    [switch]$AutoStop,
    [switch]$Open
)

$ErrorActionPreference = 'Continue'

$Script:Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Script:Port = 8100
$Script:Url = "http://127.0.0.1:$($Script:Port)/"
$Script:Compose = Join-Path $Script:Root 'compose.yaml'
$Script:AgentExe = Join-Path $Script:Root '.venv\Scripts\cn-agent.exe'
$Script:LogFile = Join-Path $Script:Root 'state\launcher.log'
$Script:HasUi = $false
$Script:ConsoleMode = ($Check -or $AutoStart)
$Script:ServerPid = $null
$Script:DockerCache = $null
$Script:DockerCacheAt = [datetime]::MinValue
$Script:Version = ''
try {
    $versionLine = Select-String -LiteralPath (Join-Path $Script:Root 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if ($versionLine) { $Script:Version = $versionLine.Matches[0].Groups[1].Value }
} catch { }

# ---------------------------------------------------------------- 基础工具
function Write-Log {
    param([string]$Text, [string]$Level = 'info')
    $line = '[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $Text
    if ($Script:LogBox) {
        $Script:LogBox.AppendText($line + [Environment]::NewLine)
        $Script:LogBox.SelectionStart = $Script:LogBox.TextLength
        $Script:LogBox.ScrollToCaret()
    }
    if ($Script:ConsoleMode) { Write-Host $line }
    try {
        if (-not (Test-Path -LiteralPath (Split-Path -Parent $Script:LogFile))) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $Script:LogFile) -Force | Out-Null
        }
        Add-Content -LiteralPath $Script:LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
    } catch { }
}

function Step-Refresh {
    if ($Script:HasUi -and [System.Windows.Forms.Application]::OpenForms.Count -gt 0) {
        [System.Windows.Forms.Application]::DoEvents()
    }
}

function Invoke-External {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$WorkingDirectory = $Script:Root
    )
    # 无窗口模式下子进程输出按系统代码页解码，中文会乱码；统一按 UTF-8 读。
    try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding -ArgumentList $false } catch { }
    $result = @{ Code = -1; Output = '' }
    try {
        Push-Location -LiteralPath $WorkingDirectory
        try {
            $out = & $FilePath @Arguments 2>&1 | Out-String
            $code = $LASTEXITCODE
            if ($null -eq $code) { $code = 0 }
            $result.Code = $code
            $result.Output = $out.Trim()
        } finally {
            Pop-Location
        }
    } catch {
        $result.Output = $_.Exception.Message
    }
    return $result
}

function Get-TailLines {
    param([string]$Text, [int]$Count = 6)
    if ([string]::IsNullOrWhiteSpace($Text)) { return '' }
    $lines = $Text -split "`r?`n"
    $tail = $lines | Select-Object -Last $Count
    return ($tail -join [Environment]::NewLine)
}

function Get-WebPid {
    $conn = Get-NetTCPConnection -LocalPort $Script:Port -State Listen -ErrorAction SilentlyContinue
    if ($conn) { return @($conn)[0].OwningProcess }
    return $null
}

function Test-Web {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$($Script:Port)/api/overview" -UseBasicParsing -TimeoutSec 2
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Find-DockerDesktop {
    $candidates = @(
        (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'),
        (Join-Path $env:ProgramFiles 'Docker\Docker Desktop.exe')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
    return $null
}

function Get-DockerInfo {
    param([switch]$Fresh)
    if (-not $Fresh -and $Script:DockerCache) {
        if (((Get-Date) - $Script:DockerCacheAt).TotalSeconds -lt 12) {
            return $Script:DockerCache
        }
    }
    $info = @{ Running = $false; Version = ''; DbState = ''; DbName = '' }
    try {
        $version = & docker info --format '{{.ServerVersion}}' 2>$null
        if ($LASTEXITCODE -eq 0 -and $version) {
            $info.Running = $true
            $info.Version = ([string]($version | Select-Object -First 1)).Trim()
        }
    } catch { }
    if ($info.Running) {
        try {
            $ids = & docker compose -f $Script:Compose ps -q db 2>$null
            if ($LASTEXITCODE -eq 0 -and $ids) {
                $id = ([string]($ids | Select-Object -First 1)).Trim()
                $health = & docker inspect -f '{{.State.Health.Status}}' $id 2>$null
                $name = & docker inspect -f '{{.Name}}' $id 2>$null
                $info.DbState = ([string]($health | Select-Object -First 1)).Trim()
                $info.DbName = ([string]($name | Select-Object -First 1)).Trim().TrimStart('/')
            }
        } catch { }
    }
    $Script:DockerCache = $info
    $Script:DockerCacheAt = Get-Date
    return $info
}

function Get-ModelInfo {
    # 服务在跑时以它为准（「设置」页的选择存在 state\settings.json，优先于 .env）。
    if (Get-WebPid) {
        try {
            $live = Invoke-RestMethod -Uri "http://127.0.0.1:$($Script:Port)/api/model" -TimeoutSec 3
            if ($live.ok) { return @{ Provider = [string]$live.provider; Model = [string]$live.model } }
            return @{ Provider = ''; Model = '' }
        } catch { }
    }
    $provider = ''
    $model = ''
    $saved = Join-Path $Script:Root 'state\settings.json'
    if (Test-Path -LiteralPath $saved) {
        try {
            $json = Get-Content -LiteralPath $saved -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($json.llm_provider) {
                $provider = [string]$json.llm_provider
                $model = if ($provider -eq 'local') { [string]$json.local_model } else { [string]$json.llm_model }
                return @{ Provider = $provider; Model = $model }
            }
        } catch { }
    }
    $envFile = Join-Path $Script:Root '.env'
    if (Test-Path -LiteralPath $envFile) {
        foreach ($line in (Get-Content -LiteralPath $envFile -ErrorAction SilentlyContinue)) {
            if ($line -match '^\s*CN_LLM_PROVIDER\s*=\s*([^#]+)') { $provider = $Matches[1].Trim() }
            if ($line -match '^\s*CN_LLM_MODEL\s*=\s*([^#]+)') { $model = $Matches[1].Trim() }
        }
    }
    return @{ Provider = $provider; Model = $model }
}

function Get-Overview {
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:$($Script:Port)/api/overview" -TimeoutSec 3
    } catch {
        return $null
    }
}

function Ensure-Shortcut {
    try {
        $desktop = [Environment]::GetFolderPath('Desktop')
        if ([string]::IsNullOrWhiteSpace($desktop)) { return }
        $link = Join-Path $desktop '国内求职 Agent.lnk'
        if (Test-Path -LiteralPath $link) { return }
        # 快捷方式组件的保存接口处理中文路径会失败，所以先建英文临时名，再改名为中文。
        $temp = Join-Path $desktop 'CNJobAgentTmp.lnk'
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($temp)
        $shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $shortcut.Arguments = '-NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "' + (Join-Path $Script:Root 'launcher.ps1') + '"'
        $shortcut.WorkingDirectory = $Script:Root
        $shortcut.IconLocation = (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') + ',0'
        $shortcut.Description = 'CN job agent launcher'
        $shortcut.Save()
        Move-Item -LiteralPath $temp -Destination $link -Force
        Write-Log ('已在桌面创建快捷方式：' + $link)
    } catch {
        Write-Log ('创建桌面快捷方式失败：' + $_.Exception.Message) 'warn'
    }
}

# ---------------------------------------------------------------- 启动 / 停止
function Start-Stack {
    param([switch]$OpenBrowser)

    if (Get-WebPid) {
        Write-Log '网页服务已经在运行，不重复启动。'
        if ($OpenBrowser) { Open-App }
        return $true
    }

    Write-Log '开始启动。'
    if (-not (Test-Path -LiteralPath $Script:AgentExe)) {
        Write-Log '找不到虚拟环境：.venv\Scripts\cn-agent.exe。请先双击 install.bat 安装。' 'bad'
        return $false
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Script:Root '.env'))) {
        Write-Log '找不到 .env。请先双击 install.bat，它会生成 .env。' 'bad'
        return $false
    }
    Write-Log '虚拟环境和配置文件都在。'

    # 1. Docker
    $docker = Get-DockerInfo -Fresh
    if (-not $docker.Running) {
        $desktopApp = Find-DockerDesktop
        if (-not $desktopApp) {
            Write-Log 'Docker 没在运行，也没找到 Docker 桌面。请先安装并启动 Docker 桌面。' 'bad'
            return $false
        }
        Write-Log 'Docker 没在运行，正在启动 Docker 桌面（最多等 3 分钟）。'
        Start-Process -FilePath $desktopApp
        $ready = $false
        for ($i = 0; $i -lt 90; $i++) {
            Start-Sleep -Seconds 2
            if ((Get-DockerInfo -Fresh).Running) { $ready = $true; break }
            if ($i % 5 -eq 4) { Write-Log ('Docker 启动中，已等 {0} 秒。' -f (($i + 1) * 2)) }
            Step-Refresh
        }
        if (-not $ready) {
            Write-Log 'Docker 3 分钟内没有就绪，放弃启动。' 'bad'
            return $false
        }
        $docker = Get-DockerInfo -Fresh
    }
    Write-Log ('Docker 已就绪' + $(if ($docker.Version) { '，版本 ' + $docker.Version } else { '' }) + '。')

    # 2. 数据库容器
    Write-Log '启动数据库容器。'
    $run = Invoke-External -FilePath 'docker' -Arguments @('compose', '-f', $Script:Compose, 'up', '-d', 'db')
    if ($run.Code -ne 0) {
        Write-Log ('数据库容器启动失败：' + (Get-TailLines $run.Output)) 'bad'
        return $false
    }
    $healthy = $false
    for ($i = 0; $i -lt 60; $i++) {
        $idResult = Invoke-External -FilePath 'docker' -Arguments @('compose', '-f', $Script:Compose, 'ps', '-q', 'db')
        if ($idResult.Output) {
            $healthResult = Invoke-External -FilePath 'docker' -Arguments @('inspect', '-f', '{{.State.Health.Status}}', $idResult.Output)
            if ($healthResult.Output -eq 'healthy') { $healthy = $true; break }
        }
        Start-Sleep -Seconds 2
        if ($i % 5 -eq 4) { Write-Log ('数据库启动中，已等 {0} 秒。' -f (($i + 1) * 2)) }
        Step-Refresh
    }
    if (-not $healthy) {
        Write-Log '数据库 2 分钟内没有就绪，放弃启动。' 'bad'
        return $false
    }
    Write-Log '数据库已就绪。'

    # 3. 数据库结构
    Write-Log '升级数据库结构。'
    $migrate = Invoke-External -FilePath $Script:AgentExe -Arguments @('db', 'upgrade')
    if ($migrate.Code -ne 0) {
        Write-Log ('数据库升级失败：' + (Get-TailLines $migrate.Output)) 'bad'
        return $false
    }
    Write-Log '数据库结构已是最新。'

    # 4. 前端产物
    $dist = Join-Path $Script:Root 'frontend\dist\index.html'
    if (-not (Test-Path -LiteralPath $dist)) {
        $npm = Get-Command npm -ErrorAction SilentlyContinue
        if (-not $npm) {
            Write-Log '缺少前端构建产物，也没装 npm。网页只会显示接口文档。' 'warn'
        } else {
            $frontend = Join-Path $Script:Root 'frontend'
            $nodeModules = Join-Path $frontend 'node_modules'
            if (-not (Test-Path -LiteralPath $nodeModules)) {
                Write-Log '第一次运行：安装前端依赖（需要几分钟）。'
                $install = Invoke-External -FilePath 'npm' -Arguments @('ci') -WorkingDirectory $frontend
                if ($install.Code -ne 0) {
                    Write-Log ('前端依赖安装失败：' + (Get-TailLines $install.Output)) 'warn'
                }
            }
            Write-Log '构建前端页面。'
            $build = Invoke-External -FilePath 'npm' -Arguments @('run', 'build') -WorkingDirectory $frontend
            if ($build.Code -ne 0) {
                Write-Log ('前端构建失败：' + (Get-TailLines $build.Output)) 'warn'
            } else {
                Write-Log '前端页面已构建。'
            }
        }
    }

    # 5. 网页服务
    Write-Log '启动网页服务。'
    $process = Start-Process -FilePath $Script:AgentExe -ArgumentList @('serve', '--port', $Script:Port) `
        -WorkingDirectory $Script:Root -WindowStyle Hidden -PassThru
    $Script:ServerPid = $process.Id

    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        if ($process.HasExited) {
            Write-Log '网页服务启动后立刻退出。看命令行的报错，或用「环境自检」查数据库和模型。' 'bad'
            return $false
        }
        if (Test-Web) { $ready = $true; break }
        if ($i % 5 -eq 4) { Write-Log ('等待网页服务就绪，已等 {0} 秒。' -f ($i + 1)) }
        Step-Refresh
    }
    if (-not $ready) {
        Write-Log '网页服务 60 秒内没有就绪。' 'bad'
        return $false
    }
    Write-Log '网页服务已就绪。'

    if ($OpenBrowser) { Open-App }
    return $true
}

function Open-App {
    # 第一次用、还有设置没完成时，直接打开「设置」页。
    $target = $Script:Url
    try {
        $setup = Invoke-RestMethod -Uri "http://127.0.0.1:$($Script:Port)/api/setup" -TimeoutSec 20
        if (-not $setup.ready) {
            $todo = @($setup.checks.PSObject.Properties | Where-Object { -not $_.Value.ok })
            Write-Log ('还有 {0} 项设置没完成：{1}。已打开「设置」页。' -f $todo.Count, (($todo | ForEach-Object { $_.Value.title }) -join '、')) 'warn'
            $target = $Script:Url + 'setup'
        }
    } catch { }
    Start-Process $target
    Write-Log ('已在浏览器打开 ' + $target)
}

function Stop-Stack {
    $webPid = Get-WebPid
    if (-not $webPid) {
        Write-Log '网页服务没有在运行。'
        return $true
    }
    Write-Log ('正在停止网页服务，进程 {0}。' -f $webPid)
    Stop-Process -Id $webPid -Force -ErrorAction SilentlyContinue
    if ($Script:ServerPid) {
        Stop-Process -Id $Script:ServerPid -Force -ErrorAction SilentlyContinue
    }
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Milliseconds 300
        if (-not (Get-WebPid)) { break }
    }
    if (Get-WebPid) {
        Write-Log '网页服务没有完全停止，可能还有残留进程。' 'warn'
        return $false
    }
    Write-Log '网页服务已停止。数据库继续运行，下次启动更快。'
    return $true
}

function Invoke-SelfCheck {
    Write-Log '—— 环境自检 ——'
    $ok = $true

    if (Test-Path -LiteralPath $Script:AgentExe) {
        Write-Log '虚拟环境：正常。'
    } else {
        Write-Log '虚拟环境：缺失。双击 install.bat 安装。' 'bad'
        $ok = $false
    }

    if (Test-Path -LiteralPath (Join-Path $Script:Root '.env')) {
        Write-Log '.env：存在。'
    } else {
        Write-Log '.env：缺失。双击 install.bat 生成。' 'bad'
        $ok = $false
    }

    $dist = Join-Path $Script:Root 'frontend\dist\index.html'
    if (Test-Path -LiteralPath $dist) {
        Write-Log '前端页面：已构建。'
    } else {
        Write-Log '前端页面：未构建，网页只显示接口。' 'warn'
    }

    $docker = Get-DockerInfo -Fresh
    if ($docker.Running) {
        Write-Log ('Docker：运行中，版本 {0}。' -f $docker.Version)
        if ($docker.DbState -eq 'healthy') {
            Write-Log ('数据库：健康，容器 {0}。' -f $docker.DbName)
        } elseif ($docker.DbState) {
            Write-Log ('数据库：容器状态 {0}，可能还在启动。' -f $docker.DbState) 'warn'
        } else {
            Write-Log '数据库：容器还没创建，启动时会自动创建。' 'warn'
        }
    } else {
        Write-Log 'Docker：没在运行，启动时会尝试拉起 Docker 桌面。' 'warn'
    }

    $model = Get-ModelInfo
    if ($model.Provider -eq 'local') {
        Write-Log ('模型：本机模型 {0}，数据不出电脑。' -f $model.Model)
    } elseif ($model.Provider) {
        Write-Log ('模型：{0} · {1}，岗位文本会发往该服务商。' -f $model.Provider, $model.Model)
    } else {
        Write-Log '模型：还没选。启动后在网页「设置」页选本机模型或云端 API。' 'warn'
    }

    if (Get-WebPid) {
        Write-Log ('网页服务：运行中，端口 {0}。' -f $Script:Port)
    } else {
        Write-Log '网页服务：未运行。'
    }

    Write-Log '运行 cn-agent doctor（会连数据库，稍等）。'
    $doctor = Invoke-External -FilePath $Script:AgentExe -Arguments @('doctor')
    if ($doctor.Output) {
        foreach ($line in ($doctor.Output -split "`r?`n")) {
            if (-not [string]::IsNullOrWhiteSpace($line)) { Write-Log ('  ' + $line) }
        }
    }
    if ($doctor.Code -eq 0) {
        Write-Log '自检结论：正常。'
    } else {
        Write-Log '自检结论：有问题，见上面逐项结果。' 'bad'
        $ok = $false
    }
    return $ok
}

# ---------------------------------------------------------------- 界面
function Show-Launcher {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing

    try {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public class LauncherDpi {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
'@
        [LauncherDpi]::SetProcessDPIAware() | Out-Null
    } catch { }

    $Script:HasUi = $true

    $bg = [System.Drawing.Color]::FromArgb(246, 246, 243)
    $surface = [System.Drawing.Color]::White
    $border = [System.Drawing.Color]::FromArgb(227, 227, 222)
    $text = [System.Drawing.Color]::FromArgb(22, 23, 26)
    $muted = [System.Drawing.Color]::FromArgb(110, 110, 105)
    $good = [System.Drawing.Color]::FromArgb(43, 122, 75)
    $bad = [System.Drawing.Color]::FromArgb(178, 65, 42)
    $warn = [System.Drawing.Color]::FromArgb(165, 98, 10)
    $neutral = [System.Drawing.Color]::FromArgb(74, 79, 89)

    function New-Font([string]$Name, [float]$Size, [string]$Style = 'Regular') {
        try { return New-Object System.Drawing.Font($Name, $Size, [System.Drawing.FontStyle]$Style) }
        catch { return New-Object System.Drawing.Font('Segoe UI', $Size) }
    }

    $Script:FontUi = New-Font 'Microsoft YaHei UI' 9
    $fontTitle = New-Font 'Microsoft YaHei UI' 15 'Bold'
    $fontMono = New-Font 'Consolas' 8.75

    $form = New-Object System.Windows.Forms.Form
    $form.Text = '国内求职 Agent · 启动器' + $(if ($Script:Version) { ' · v' + $Script:Version } else { '' })
    $form.ClientSize = New-Object System.Drawing.Size(700, 680)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedSingle'
    $form.MaximizeBox = $false
    $form.BackColor = $bg
    $form.Font = $Script:FontUi
    $form.AutoScaleMode = 'Dpi'
    $form.AutoScaleDimensions = New-Object System.Drawing.SizeF(96, 96)

    function New-Text([string]$Value, [int]$X, [int]$Y, [int]$W, [int]$H, $Font, $Color) {
        $label = New-Object System.Windows.Forms.Label
        $label.Text = $Value
        $label.Location = New-Object System.Drawing.Point($X, $Y)
        $label.Size = New-Object System.Drawing.Size($W, $H)
        $label.Font = $Font
        $label.ForeColor = $Color
        $label.BackColor = [System.Drawing.Color]::Transparent
        $label.AutoSize = $false
        return $label
    }

    $title = New-Text '国内求职 Agent' 20 16 460 30 $fontTitle $text
    $form.Controls.Add($title)
    $subtitle = New-Text '从企业官网找岗位，逐条对照你的经历' 20 50 660 20 $Script:FontUi $muted
    $form.Controls.Add($subtitle)

    $statusPanel = New-Object System.Windows.Forms.Panel
    $statusPanel.Location = New-Object System.Drawing.Point(20, 80)
    $statusPanel.Size = New-Object System.Drawing.Size(660, 128)
    $statusPanel.BackColor = $surface
    $statusPanel.Add_Paint({
        param($sender, $eventArgs)
        $pen = New-Object System.Drawing.Pen($border)
        $eventArgs.Graphics.DrawRectangle($pen, 0, 0, ($sender.Width - 1), ($sender.Height - 1))
        $pen.Dispose()
    })
    $form.Controls.Add($statusPanel)

    $Script:Rows = @{}
    $rowKeys = @(
        @{ Key = 'web'; Name = '网页服务' },
        @{ Key = 'db'; Name = '数据库' },
        @{ Key = 'docker'; Name = 'Docker' },
        @{ Key = 'model'; Name = '模型' }
    )
    for ($r = 0; $r -lt $rowKeys.Count; $r++) {
        $key = $rowKeys[$r].Key
        $y = 12 + $r * 28
        $dot = New-Text '●' 14 ($y + 2) 16 18 $Script:FontUi $muted
        $statusPanel.Controls.Add($dot)
        $name = New-Text $rowKeys[$r].Name 36 $y 96 20 $Script:FontUi $text
        $statusPanel.Controls.Add($name)
        $value = New-Text '' 132 $y 512 20 $Script:FontUi $neutral
        $statusPanel.Controls.Add($value)
        $Script:Rows[$key] = @{ Dot = $dot; Value = $value }
    }

    function New-Button([string]$Value, [int]$X, [int]$Y, [int]$W, [int]$H, [bool]$Primary) {
        $button = New-Object System.Windows.Forms.Button
        $button.Text = $Value
        $button.Location = New-Object System.Drawing.Point($X, $Y)
        $button.Size = New-Object System.Drawing.Size($W, $H)
        $button.FlatStyle = 'Flat'
        $button.Font = $Script:FontUi
        $button.Cursor = 'Hand'
        $button.UseVisualStyleBackColor = $false
        if ($Primary) {
            $button.BackColor = $text
            $button.ForeColor = [System.Drawing.Color]::White
            $button.FlatAppearance.BorderColor = $text
            $button.FlatAppearance.MouseOverBackColor = [System.Drawing.Color]::FromArgb(46, 48, 54)
            $button.FlatAppearance.MouseDownBackColor = [System.Drawing.Color]::FromArgb(66, 68, 74)
        } else {
            $button.BackColor = $surface
            $button.ForeColor = $text
            $button.FlatAppearance.BorderColor = [System.Drawing.Color]::FromArgb(200, 200, 194)
            $button.FlatAppearance.MouseOverBackColor = [System.Drawing.Color]::FromArgb(242, 242, 238)
            $button.FlatAppearance.MouseDownBackColor = [System.Drawing.Color]::FromArgb(230, 230, 225)
        }
        return $button
    }

    $btnStart = New-Button '启动并打开网页' 20 224 158 36 $true
    $btnOpen = New-Button '打开网页' 186 224 96 36 $false
    $btnStop = New-Button '停止服务' 290 224 96 36 $false
    $btnCheck = New-Button '环境自检' 394 224 96 36 $false
    $btnLogs = New-Button '打开日志目录' 498 224 112 36 $false
    $Script:BtnStart = $btnStart
    $form.Controls.AddRange(@($btnStart, $btnOpen, $btnStop, $btnCheck, $btnLogs))

    $overviewPanel = New-Object System.Windows.Forms.Panel
    $overviewPanel.Location = New-Object System.Drawing.Point(20, 276)
    $overviewPanel.Size = New-Object System.Drawing.Size(660, 44)
    $overviewPanel.BackColor = [System.Drawing.Color]::FromArgb(239, 239, 235)
    $form.Controls.Add($overviewPanel)
    $Script:OverviewLabel = New-Text '岗位  服务未运行，点上面的按钮启动' 16 13 628 20 $Script:FontUi $muted
    $overviewPanel.Controls.Add($Script:OverviewLabel)

    $logCaption = New-Text '日志' 20 332 200 20 $Script:FontUi $text
    $form.Controls.Add($logCaption)

    $Script:LogBox = New-Object System.Windows.Forms.TextBox
    $Script:LogBox.Location = New-Object System.Drawing.Point(20, 354)
    $Script:LogBox.Size = New-Object System.Drawing.Size(660, 306)
    $Script:LogBox.Multiline = $true
    $Script:LogBox.ReadOnly = $true
    $Script:LogBox.ScrollBars = 'Vertical'
    $Script:LogBox.WordWrap = $false
    $Script:LogBox.BorderStyle = 'FixedSingle'
    $Script:LogBox.BackColor = [System.Drawing.Color]::FromArgb(22, 23, 26)
    $Script:LogBox.ForeColor = [System.Drawing.Color]::FromArgb(232, 232, 228)
    $Script:LogBox.Font = $fontMono
    $form.Controls.Add($Script:LogBox)

    function Update-StatusUi {
        $webPid = Get-WebPid
        if ($webPid) {
            $Script:Rows['web'].Dot.ForeColor = $good
            $Script:Rows['web'].Value.ForeColor = $good
            $Script:Rows['web'].Value.Text = '运行中 · ' + $Script:Url
        } else {
            $Script:Rows['web'].Dot.ForeColor = $neutral
            $Script:Rows['web'].Value.ForeColor = $neutral
            $Script:Rows['web'].Value.Text = '未运行'
        }

        $docker = Get-DockerInfo
        if ($docker.Running) {
            $Script:Rows['docker'].Dot.ForeColor = $good
            $Script:Rows['docker'].Value.ForeColor = $good
            $Script:Rows['docker'].Value.Text = '运行中 · ' + $docker.Version
        } else {
            $Script:Rows['docker'].Dot.ForeColor = $bad
            $Script:Rows['docker'].Value.ForeColor = $bad
            $Script:Rows['docker'].Value.Text = '未运行'
        }

        if ($docker.Running -and $docker.DbState -eq 'healthy') {
            $Script:Rows['db'].Dot.ForeColor = $good
            $Script:Rows['db'].Value.ForeColor = $good
            $Script:Rows['db'].Value.Text = '已就绪 · 容器 ' + $docker.DbName
        } elseif ($docker.Running -and $docker.DbState) {
            $Script:Rows['db'].Dot.ForeColor = $warn
            $Script:Rows['db'].Value.ForeColor = $warn
            $Script:Rows['db'].Value.Text = '状态 ' + $docker.DbState + ' · 容器 ' + $docker.DbName
        } else {
            $Script:Rows['db'].Dot.ForeColor = $neutral
            $Script:Rows['db'].Value.ForeColor = $neutral
            $Script:Rows['db'].Value.Text = '未启动 · 启动时自动创建'
        }

        $model = Get-ModelInfo
        if ($model.Provider -eq 'local') {
            $Script:Rows['model'].Dot.ForeColor = $good
            $Script:Rows['model'].Value.ForeColor = $neutral
            $Script:Rows['model'].Value.Text = '本机模型 · ' + $model.Model + ' · 数据不出电脑'
        } elseif ($model.Provider) {
            $Script:Rows['model'].Dot.ForeColor = $warn
            $Script:Rows['model'].Value.ForeColor = $neutral
            $Script:Rows['model'].Value.Text = $model.Provider + ' · ' + $model.Model + ' · 岗位文本发往该服务商'
        } else {
            $Script:Rows['model'].Dot.ForeColor = $neutral
            $Script:Rows['model'].Value.Text = '未配置'
        }
    }

    function Update-OverviewUi {
        $overview = Get-Overview
        if ($overview -and $overview.postings) {
            $p = $overview.postings
            $Script:OverviewLabel.Text = '岗位  新 {0} · 待确认 {1} · 已匹配 {2} · 已排除 {3}' -f $p.new, $p.review, $p.matched, $p.screened_out
            $Script:OverviewLabel.ForeColor = $text
        } else {
            $Script:OverviewLabel.Text = '岗位  服务未运行，点上面的按钮启动'
            $Script:OverviewLabel.ForeColor = $muted
        }
    }

    $btnStart.Add_Click({
        $Script:BtnStart.Enabled = $false
        $Script:BtnStop.Enabled = $false
        try {
            Start-Stack -OpenBrowser | Out-Null
        } catch {
            Write-Log ('启动过程出错：' + $_.Exception.Message) 'bad'
        }
        Update-StatusUi
        Update-OverviewUi
        $Script:BtnStart.Enabled = $true
        $Script:BtnStop.Enabled = $true
    })

    $btnOpen.Add_Click({
        Start-Process $Script:Url
        Write-Log ('打开 ' + $Script:Url)
    })

    $btnStop.Add_Click({
        try { Stop-Stack | Out-Null } catch { Write-Log ('停止过程出错：' + $_.Exception.Message) 'bad' }
        Update-StatusUi
        Update-OverviewUi
    })

    $btnCheck.Add_Click({
        $Script:BtnStart.Enabled = $false
        try { Invoke-SelfCheck | Out-Null } catch { Write-Log ('自检出错：' + $_.Exception.Message) 'bad' }
        Update-StatusUi
        $Script:BtnStart.Enabled = $true
    })

    $btnLogs.Add_Click({
        $dir = Split-Path -Parent $Script:LogFile
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        Start-Process explorer.exe $dir
    })

    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 3000
    $timer.Add_Tick({
        try { Update-StatusUi; if (Get-WebPid) { Update-OverviewUi } } catch { }
    })
    $Script:Timer = $timer

    $form.Add_Shown({
        Ensure-Shortcut
        Write-Log '启动器已打开。点「启动并打开网页」开始。'
        Update-StatusUi
        Update-OverviewUi
        $timer.Start()
    })
    $form.Add_FormClosed({
        $timer.Stop()
    })

    [System.Windows.Forms.Application]::Run($form)
}

# ---------------------------------------------------------------- 入口
$Script:ConsoleMode = ($Check -or $AutoStart)
if ($Script:ConsoleMode) {
    try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding -ArgumentList $false } catch { }
}

if ($Check) {
    Invoke-SelfCheck | Out-Null
    exit 0
}

if ($AutoStart) {
    $ok = Start-Stack -OpenBrowser:$Open
    if ($AutoStop) { Stop-Stack | Out-Null }
    if ($ok) { Write-Log '无界面启动验证通过。' } else { Write-Log '无界面启动验证失败。' 'bad' }
    exit ([int](-not $ok))
}

try {
    Show-Launcher
} catch {
    Write-Log ('启动器出错：' + $_.Exception.Message) 'bad'
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show(('启动器出错：' + $_.Exception.Message + [Environment]::NewLine + '详细信息见 state\launcher.log'), '国内求职 Agent') | Out-Null
    } catch { }
    exit 1
}
