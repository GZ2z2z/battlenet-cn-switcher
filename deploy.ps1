$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "=== 国服暴雪战网多用户切换器 · 新电脑一键部署 ===" -ForegroundColor Cyan

# 1. 确保 uv 已安装
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "[1/4] 未检测到 uv，正在自动下载并安装..." -ForegroundColor Yellow
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;" + $env:Path
} else {
    Write-Host "[1/4] 已检测到 uv: $(uv --version)" -ForegroundColor Green
}

# 2. 同步 Python 3.12 运行时与 PySide6 依赖
Write-Host "[2/4] 正在配置独立 Python 环境与界面依赖..." -ForegroundColor Cyan
uv sync --no-dev
if ($LASTEXITCODE -ne 0) {
    throw "依赖安装失败，请检查网络连接后重试。"
}

# 3. 执行首次自动识别战网路径与创建桌面快捷方式
Write-Host "[3/4] 正在自动识别本机战网并生成桌面快捷方式..." -ForegroundColor Cyan
uv run python -m bnet_switcher.main --init-only
if ($LASTEXITCODE -ne 0) {
    throw "自动初始化配置失败。"
}

# 4. 启动切换器主界面
Write-Host "[4/4] 部署完成！正在启动切换器..." -ForegroundColor Green
Start-Process -FilePath (Join-Path $Root ".venv\Scripts\pythonw.exe") -ArgumentList "-m bnet_switcher.main" -WorkingDirectory $Root
