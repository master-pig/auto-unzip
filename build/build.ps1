# 自动二重解压工具 —— 打包脚本
#
# 用法（在项目根目录）：
#   powershell -ExecutionPolicy Bypass -File build/build.ps1
#
# 产物：
#   dist\AutoUnzip-<版本>.zip      上传到 GitHub Release 的文件
#
# 中间目录（可原地试运行，不入库）：
#   build\stage\AutoUnzip\         AutoUnzip.exe + _internal\
#
# 版本号来源：build\version_info.txt。
# 该文件里 filevers / prodvers 元组与 FileVersion / ProductVersion 字符串
# 由 PyInstaller 分别写入、互不联动，四处必须一起改；本脚本会校验一致性，
# 不一致即报错退出（见 build\versioning.py）。
#
# 本文件必须以 UTF-8 BOM 保存：PowerShell 5.1 对无 BOM 文件按 ANSI 解析，
# 中文注释会导致语法错误。用 python build\ensure_bom.py 补 BOM。

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Push-Location $root

try {
    Write-Host "== 检查前置条件 ==" -ForegroundColor Cyan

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

    # 发行包里要带这两个文件：README 是用户文档，
    # THIRD-PARTY-NOTICES 是 7-Zip 的 LGPL 许可声明，缺了就违反分发要求。
    $readme = Join-Path $root "README.md"
    $notices = Join-Path $root "THIRD-PARTY-NOTICES.txt"
    foreach ($doc in @($readme, $notices)) {
        if (-not (Test-Path $doc)) {
            throw "缺少发行文档：$doc"
        }
    }

    # ---- 版本号：解析 filevers，并校验四处版本号一致 ----
    # filevers / prodvers 元组与 FileVersion / ProductVersion 字符串由
    # PyInstaller 分别写入、互不联动。只改 filevers 会让 zip 名变了而
    # 属性页仍显示旧版本号，因此在这里挡住。
    $versioning = Join-Path $root "build\versioning.py"
    $version = & $python $versioning $versionFile
    if ($LASTEXITCODE -ne 0) {
        throw "版本号解析失败：$version"
    }
    Write-Host "版本号：$version"

    Write-Host "== 清理旧产物 ==" -ForegroundColor Cyan
    foreach ($item in @("build\stage", "build\pyi")) {
        $path = Join-Path $root $item
        if (Test-Path $path) { Remove-Item -Recurse -Force $path }
    }
    $stage = Join-Path $root "build\stage\AutoUnzip"

    Write-Host "== 开始打包（onedir）==" -ForegroundColor Cyan
    & $python -m PyInstaller --noconfirm --clean `
        --onedir `
        --windowed `
        --version-file $versionFile `
        --name AutoUnzip `
        --distpath (Join-Path $root "build\stage") `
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

    $exe = Join-Path $stage "AutoUnzip.exe"
    $internal = Join-Path $stage "_internal"
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller 退出码 $LASTEXITCODE，打包中止"
    }
    if (-not (Test-Path $exe)) {
        throw "打包失败：未生成 $exe"
    }
    if (-not (Test-Path $internal)) {
        throw "打包失败：未生成 $internal"
    }

    # 裁剪 Tcl/Tk 数据。这些是 tkinter 的配套资源，实际只用到中文/英文
    # 和少量编码，其余是几十种语言的消息包和大批不用的时区数据。
    # 不裁剪的话 _internal 里有近 800 个用不到的文件。
    Write-Host "== 裁剪 Tcl/Tk 资源 ==" -ForegroundColor Cyan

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

    # Tcl 的版本兼容脚本。8.6 是当前运行时，但 8.4/8.5 目录里放着
    # msgcat、platform 等 .tm 模块（如 tcl8/8.5/msgcat-1.6.1.tm），
    # 删掉后 package require msgcat 失败，clock format 会连带不可用。
    # 这些目录保持不动：体积很小，删了换来的收益远低于功能退化。

    # 裁剪规则一旦写错，程序照样能启动，但界面会乱码或时区失效。
    # 这里不只检查文件在不在——msgcat 被删时四个 tzdata 文件仍在，
    # 时区格式化却已经死了。所以直接起一个 Tcl 解释器验证功能。
    $probe = @"
import os, tkinter
base = r'$internal'
os.environ['TCL_LIBRARY'] = os.path.join(base, '_tcl_data')
os.environ['TK_LIBRARY'] = os.path.join(base, '_tk_data')
root = tkinter.Tk()
root.withdraw()
try:
    root.tk.eval('package require msgcat')
    out = root.tk.eval('clock format 1700000000 -timezone :Asia/Shanghai')
    print(out)
finally:
    root.destroy()
"@
    $probeFile = Join-Path $root "build\probe_tcl.py"
    Set-Content -Path $probeFile -Value $probe -Encoding UTF8
    $clockOut = & $python $probeFile 2>&1
    $probeExit = $LASTEXITCODE
    Remove-Item $probeFile -Force -ErrorAction SilentlyContinue
    if ($probeExit -ne 0) {
        throw "裁剪后 Tcl 功能自检失败（msgcat/时区不可用）：$clockOut"
    }
    if ($clockOut -notmatch '2023') {
        throw "裁剪后 clock format 输出异常：$clockOut"
    }

    foreach ($rel in @(
        "_tcl_data\msgs\zh_cn.msg",
        "_tcl_data\tzdata\Asia\Shanghai",
        "_tk_data\msgs\en.msg"
    )) {
        $p = Join-Path $internal $rel
        if (-not (Test-Path $p)) {
            throw "裁剪后缺少关键资源：$p"
        }
    }

    # 发行文档与 exe 同层，解压即可看到
    Write-Host "== 补入发行文档 ==" -ForegroundColor Cyan
    Copy-Item $readme  (Join-Path $stage "README.md") -Force
    Copy-Item $notices (Join-Path $stage "THIRD-PARTY-NOTICES.txt") -Force

    Write-Host "== 压缩发行包 ==" -ForegroundColor Cyan
    $dist = Join-Path $root "dist"
    New-Item -ItemType Directory -Path $dist -Force | Out-Null
    $zip = Join-Path $dist ("AutoUnzip-{0}.zip" -f $version)
    # zipdir.py 成功写完后才替换同版本文件，保留历史版本。

    # 不用 Compress-Archive：PowerShell 5.1 写出的条目名是
    # AutoUnzip\AutoUnzip.exe（反斜杠），不符合 ZIP 规范，7-Zip、Linux
    # unzip、macOS 归档实用工具会把它当成单个文件名，解压结果全部平铺。
    # build/zipdir.py 用标准库 zipfile 写规范的 / 分隔符。
    $zipper = Join-Path $root "build\zipdir.py"
    & $python $zipper $stage $zip
    if ($LASTEXITCODE -ne 0) {
        throw "压缩失败：zipdir.py 退出码 $LASTEXITCODE"
    }
    if (-not (Test-Path $zip)) {
        throw "压缩失败：未生成 $zip"
    }
    $zipSize = (Get-Item $zip).Length
    if ($zipSize -le 0) {
        throw "压缩失败：$zip 大小为 0"
    }

    # 兜底断言：条目名出现反斜杠即说明压缩路径被换回 Compress-Archive 一类
    # 实现，这类包含规范缺陷，不要发出去。
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $badEntries = @($archive.Entries | Where-Object { $_.FullName -like '*\*' })
        if ($badEntries.Count -gt 0) {
            throw "zip 条目名含反斜杠，不符合规范：$($badEntries[0].FullName)"
        }
        if (-not ($archive.Entries | Where-Object { $_.FullName -eq "AutoUnzip/AutoUnzip.exe" })) {
            throw "zip 内缺少 AutoUnzip/AutoUnzip.exe，顶层结构不对"
        }
        # 发行文档必须在 exe 同层：README 是用户文档，
        # THIRD-PARTY-NOTICES 承载 LGPL 声明，缺了不该发出去。
        foreach ($doc in @("AutoUnzip/README.md", "AutoUnzip/THIRD-PARTY-NOTICES.txt")) {
            if (-not ($archive.Entries | Where-Object { $_.FullName -eq $doc })) {
                throw "zip 内缺少 $doc"
            }
        }
    }
    finally {
        $archive.Dispose()
    }

    # 旧目录布局的残留。本脚本不再向根目录摊产物，但旧版本留下的副本
    # 不会被更新，留着容易和 dist 里的新版混淆。只提示，不自动删除。
    $stale = @()
    foreach ($old in @("AutoUnzip.exe", "_internal")) {
        if (Test-Path (Join-Path $root $old)) { $stale += $old }
    }
    if ($stale.Count -gt 0) {
        Write-Host ""
        Write-Host "注意：项目根目录仍有旧布局产物：$($stale -join ', ')" -ForegroundColor Yellow
        Write-Host "      它们来自旧版脚本，本次构建没有更新它们，可以删除。"
    }

    Write-Host ""
    Write-Host "== 打包完成 ==" -ForegroundColor Green
    Write-Host ("产物：{0}" -f $zip)
    Write-Host ("大小：{0:N1} MB" -f ($zipSize / 1MB))
    Write-Host ("可试运行目录：{0}" -f $stage)
    Write-Host ""
    Write-Host "将该 zip 上传到 GitHub Release 即可分发。"
}
finally {
    Pop-Location
}
