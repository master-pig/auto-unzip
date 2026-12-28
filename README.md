# 自动二重解压工具

Windows 桌面工具，自动识别分卷、解压外层归档，再根据文件头识别并解压内层归档。
支持为两层分别设置密码。对于单层压缩包，程序直接输出其中的文件。

## 下载

到 [Releases](https://github.com/master-pig/auto-unzip/releases/latest) 页面，
下载最新版本的 `AutoUnzip-<版本>.zip`。

把下载到的 zip 解压，得到一个 `AutoUnzip` 文件夹，双击里面的 `AutoUnzip.exe`
即可运行。

> 注意：必须解压后再运行，不要直接在压缩包里双击 exe。
> `AutoUnzip.exe` 依赖同级的 `_internal` 文件夹，只把 exe 单独复制出来是跑不起来的。

对方电脑**不需要**装 Python，也**不需要**装 7-Zip——发行包中已包含运行时和解压组件。

发行包使用 PyInstaller 文件夹模式，运行时依赖位于同级的 _internal 文件夹。

如果提示缺少解压组件，请检查解压后的文件夹中是否包含
`_internal\7z.exe` 和 `_internal\7z.dll`。缺失时请重新获取完整发行包。

## 怎么用

1. 双击 `AutoUnzip.exe`
2. 点「选择…」，选那个 `.001` 文件（选 `.002` 也行，程序会自己找齐）
3. 填第一层密码；第二层密码留空就表示和第一层相同
4. 确认输出目录（默认是压缩包旁边的 `解压完成`）
5. 点「开始解压」

成功后会弹提示，并解锁「删除源文件和中间文件」按钮。

## 几个说明

**分卷不用一个个选。** 只要它们都在同一个文件夹里，选任意一个都行。

**内层包的后缀是错的也没关系。** 程序不靠后缀判断格式，靠文件头内容识别。
`inner.789`、`inner`、`inner.txt` 都能正常认出来。

**密码错了可以原地重试。** 第二层密码输错时，程序只重解第二层，
**不会重跑第一层**（分卷动辄十几 GB，重解很费时间）。

**解压和覆盖。** 第一层优先在源文件旁创建随机暂存目录，第二层在输出目录内单独解压。
程序核对本次文件后逐个写入输出目录，已有的同名文件会被替换。写入中途失败时，
已写入的文件会留在输出目录。空包、缺卷或文件核对失败时，请查看日志中的原因。

**清理。** 成功后程序自动清除本次暂存文件。手动删除源文件需要二次确认，
程序会跳过检测到已被替换或修改的源文件。失败时会保留第一层暂存目录，便于排查。

## 本地数据与隐私

- 默认不记住密码。勾选「记住密码」并开始解压后，程序通过 Windows DPAPI
  加密保存密码。配置文件位于 `%APPDATA%\AutoUnzip\config.json`，勾选「以后都用这个目录」后会保存默认输出路径。
- 程序通过标准输入向 7-Zip 传递密码。密码不能包含换行符。
- 日志优先保存在 `%APPDATA%\AutoUnzip\logs`，写入失败时依次尝试
  `%LOCALAPPDATA%\AutoUnzip\logs` 和程序旁的 `logs`。可从界面打开实际日志目录。
  日志会替换当前用户主目录前缀，仍可能包含文件名、其他路径和错误详情。公开反馈前请检查并删去私人信息。
- 解压失败或取消重试后，暂存目录可能包含已解密的文件。可按日志中的位置找到并清理。

## 自己打包

项目没有把构建产物入库，需要从源码自行构建。

**前置条件**

- Windows 10/11 x64
- Python 3.11
- PowerShell 5.1 或更高

**准备构建环境**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

虚拟环境必须建在项目内的 `.venv`，打包脚本固定从这个路径取解释器。

**执行打包**

```powershell
powershell -ExecutionPolicy Bypass -File build\build.ps1
```

脚本会依次完成：用 PyInstaller 以 onedir 方式构建、裁剪用不到的 Tcl/Tk 资源、
补入 `README.md`、`LICENSE` 与 `THIRD-PARTY-NOTICES.txt`、压缩成发行包。

**产物**

```
dist\AutoUnzip-<版本>.zip
```

这个 zip 就是上传到 Release 的文件，约 10 MB。构建过程的中间目录是
`build\stage\AutoUnzip\`，也可以直接在里面试运行 `AutoUnzip.exe`。

**版本号来源**

版本号的唯一来源是 `build\version_info.txt`，里面有四处需要同步修改：

- `filevers=(a, b, c, d)` —— 决定 zip 文件名（取前三段）
- `prodvers=(a, b, c, d)`
- `StringStruct(u'FileVersion', u'...')` —— 属性页显示的文件版本
- `StringStruct(u'ProductVersion', u'...')` —— 属性页显示的产品版本

前三段与三个值必须一致。前两项写入 exe 的固定版本信息，后两项写入属性页
显示值，PyInstaller 分别写入、互不联动：只改 `filevers` 时 zip 名会变，
但右键属性仍显示旧版本号。打包脚本会校验四者一致，不一致直接报错退出。

## 从源码运行

```bash
# 建虚拟环境（必须，不要装进全局 Python）
py -3.11 -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt

# 启动
./.venv/Scripts/python.exe -m src.main

# 跑测试
./.venv/Scripts/python.exe -m pytest
```

## 发版

1. 修改 `build\version_info.txt`：`filevers` / `prodvers` 的元组，以及
   `FileVersion` / `ProductVersion` 两个字符串，改成新版本号。
2. 执行打包：

   ```powershell
   powershell -ExecutionPolicy Bypass -File build\build.ps1
   ```

3. 提交改动并打 tag（tag 名带 `v` 前缀，与版本号一致）：

   ```bash
   git add build/version_info.txt
   git commit -m "chore: bump version to <版本>"
   git tag v<版本>
   git push origin master
   git push origin v<版本>
   ```

4. 在 GitHub 仓库页面进入 **Releases** → **Draft a new release**，选择刚推上去的
   tag，标题填版本号，附件上传 `dist\AutoUnzip-<版本>.zip`，写好更新说明后发布。

## 已知限制

- 只支持 Windows 10/11 x64。
- 一次处理一个压缩包（不做批量队列）。
- 不做密码爆破。
- 分卷必须放在同一个文件夹里，不支持跨目录。
- 最多解压两层，第三层压缩包作为文件保留。

## 许可证

AutoUnzip 的原创代码采用 [MIT 许可证](LICENSE)，版权所有 © 2026 master-pig。
分发本软件的副本或实质性部分时，请保留版权声明和许可声明。

第三方组件按各自的许可条款分发，详见 [第三方声明](THIRD-PARTY-NOTICES.txt)。

## 第三方组件

内置 7-Zip 26.06 x64（`7z.exe` + `7z.dll`），
Copyright (C) 1999-2026 Igor Pavlov，以 GNU LGPL 分发。
许可全文见 `_internal\License.txt`；与 `AutoUnzip.exe` 同层的
`THIRD-PARTY-NOTICES.txt` 另附 7-Zip 许可声明与 unRAR 限制说明。
