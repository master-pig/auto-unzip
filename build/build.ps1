# 自动二重解压工具 —— 打包脚本
#
# 用法（在项目根目录）：
#   powershell -ExecutionPolicy Bypass -File build/build.ps1
#
# 产物（都在项目根目录，和 README 放一起）：
#   AutoUnzip.exe
#   _internal\          必须和 exe 同层
#
# 分发：把这两个一起压缩成 zip。

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Push-Location $root

try {
    $python = Join-Path $root ".venv\Scripts\python.exe"
    if (-not (Test-Path $python)) {
        throw "找不到虚拟环境解释器：$python`n请先创建：py -3.11 -m venv .venv"
    }

    $versionFile = Join-Path $root "build\version_info.txt"
    if (-not (Test-Path $versionFile)) {
        throw "缺少版本信息文件：$versionFile"
    }

    $assets = Join-Path $root "src\assets"
    foreach ($name in @("7z.exe", "7z.dll", "License.txt")) {
        $item = Join-Path $assets $name
        if (-not (Test-Path $item)) {
            throw "缺少打包资源：$item"
        }
    }

    Write-Host "== 清理旧产物 ==" -ForegroundColor Cyan
    foreach ($item in @("build\pyi", "AutoUnzip.exe", "_internal")) {
        $path = Join-Path $root $item
        if (Test-Path $path) { Remove-Item -Recurse -Force $path }
    }

    $stage = Join-Path $root "build\pyi\stage"

    Write-Host "== 开始打包（onedir）==" -ForegroundColor Cyan
    & $python -m PyInstaller --noconfirm --clean `
        --onedir `
        --windowed `
        --version-file (Join-Path $root "build\version_info.txt") `
        --name AutoUnzip `
        --distpath $stage `
        --workpath (Join-Path $root "build\pyi") `
        --specpath (Join-Path $root "build\pyi") `
        --paths (Join-Path $root "src") `
        --add-binary "$assets\7z.exe;." `
        --add-binary "$assets\7z.dll;." `
        --add-data "$assets\License.txt;." `
        --hidden-import core.archiver `
        --hidden-import core.config `
        --hidden-import core.envfix `
        --hidden-import core.logging_setup `
        --hidden-import core.magic `
        --hidden-import core.pipeline `
        --hidden-import core.scan `
        --hidden-import core.volumes `
        --hidden-import ui.window `
        (Join-Path $root "src\main.py")

    $built = Join-Path $stage "AutoUnzip\AutoUnzip.exe"
    if (-not (Test-Path $built)) {
        throw "打包失败：未生成 $built"
    }

    # onedir 的 exe 必须和 _internal 同层才能找到依赖。
    # 为了让它和 README 平级，这两样都摊到项目根目录。
    Write-Host "== 布置产物到项目根 ==" -ForegroundColor Cyan
    Move-Item (Join-Path $stage "AutoUnzip\AutoUnzip.exe") (Join-Path $root "AutoUnzip.exe")
    Move-Item (Join-Path $stage "AutoUnzip\_internal")    (Join-Path $root "_internal")

    $exe = Join-Path $root "AutoUnzip.exe"
    if (-not (Test-Path $exe)) {
        throw "布置失败：$exe 不存在"
    }

    # 裁剪 Tcl/Tk 数据。这些是 tkinter 的配套资源，实际只用到中文/英文
    # 和少量编码，其余是几十种语言的消息包和大批不用的时区数据。
    # 不裁剪的话 _internal 里有近 800 个用不到的文件。
    Write-Host "== 裁剪 Tcl/Tk 资源 ==" -ForegroundColor Cyan
    $internal = Join-Path $root "_internal"
    $tclData = Join-Path $internal "_tcl_data"
    $tkData = Join-Path $internal "_tk_data"

    if (Test-Path $tclData) {
        # 消息包：只保留中英文
        $msgDir = Join-Path $tclData "msgs"
        if (Test-Path $msgDir) {
            Get-ChildItem $msgDir -File | Where-Object {
                $_.Name -notmatch '^(en|zh)'
            } | Remove-Item -Force -ErrorAction SilentlyContinue
        }
        # 编码表：只保留常用（UTF/GB/ISO-8859-1/ASCII）
        $encDir = Join-Path $tclData "encoding"
        if (Test-Path $encDir) {
            Get-ChildItem $encDir -File | Where-Object {
                $_.Name -notmatch '^(utf|gb|cp936|cp1252|cp437|iso8859-1|ascii|unicode|symbol)'
            } | Remove-Item -Force -ErrorAction SilentlyContinue
        }
        # 时区数据：只保留中国时区和 UTC（Tk 初始化需要至少一个）
        $tzDir = Join-Path $tclData "tzdata"
        if (Test-Path $tzDir) {
            $keepAsia = Join-Path $tzDir "Asia"
            $shanghai = Join-Path $keepAsia "Shanghai"
            $utc = Join-Path $tzDir "UTC"
            $shanghaiBak = $null
            $utcBak = $null
            if (Test-Path $shanghai) {
                $shanghaiBak = [System.IO.File]::ReadAllBytes($shanghai)
            }
            if (Test-Path $utc) {
                $utcBak = [System.IO.File]::ReadAllBytes($utc)
            }
            Get-ChildItem $tzDir -Recurse -File | Remove-Item -Force -ErrorAction SilentlyContinue
            if ($shanghaiBak) {
                New-Item -ItemType Directory -Path $keepAsia -Force | Out-Null
                [System.IO.File]::WriteAllBytes($shanghai, $shanghaiBak)
            }
            if ($utcBak) {
                [System.IO.File]::WriteAllBytes($utc, $utcBak)
            }
        }
    }

    if (Test-Path $tkData) {
        $tkMsg = Join-Path $tkData "msgs"
        if (Test-Path $tkMsg) {
            Get-ChildItem $tkMsg -File | Where-Object {
                $_.Name -notmatch '^en'
            } | Remove-Item -Force -ErrorAction SilentlyContinue
        }
        # Tk 的示例图片和文档，运行用不到
        $tkImages = Join-Path $tkData "images"
        if (Test-Path $tkImages) {
            Remove-Item $tkImages -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    # Tcl 的 8.4/8.5 兼容脚本，当前运行时是 8.6
    $legacy = Join-Path $internal "tcl8"
    if (Test-Path $legacy) {
        Get-ChildItem $legacy -Directory | Where-Object {
            $_.Name -notin @("8.6")
        } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    }


    Write-Host ""
    Write-Host "== 打包完成 ==" -ForegroundColor Green
    Write-Host "产物：$exe"
    Write-Host "依赖：$(Join-Path $root '_internal')"
    $size = ((Get-Item $exe).Length +
             (Get-ChildItem (Join-Path $root "_internal") -Recurse |
              Measure-Object -Property Length -Sum).Sum) / 1MB
    Write-Host ("总大小：{0:N1} MB" -f $size)
    Write-Host ""
    Write-Host "分发：把 AutoUnzip.exe 和 _internal 一起压缩成 zip。"
    Write-Host "注意：只发 exe 是不行的，它单独跑不起来。"
}
finally {
    Pop-Location
}
