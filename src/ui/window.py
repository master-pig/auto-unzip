"""tkinter 单窗口界面。

只负责三件事：收集用户输入、把工作交给 Pipeline、展示结果。
所有业务判断都在 core 层，这里不含任何解压逻辑。

线程约束：解压跑在后台线程，UI 只能在主线程更新。跨线程更新一律走
`root.after(0, ...)`，直接改控件会随机崩溃。
"""

from __future__ import annotations

import os
import threading

from core.envfix import ensure_tcl

# tkinter 必须在 tcl 路径就位之后再导入，否则在虚拟环境里会找不到
# tcl/tk 数据文件而直接抛 TclError。
ensure_tcl()

import tkinter as tk  # noqa: E402
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk  # noqa: E402

from core import logging_setup
from core.config import Config, load_config, load_passwords, save_config
from core.pipeline import Pipeline, Stage
from core.volumes import discover

APP_TITLE = "自动二重解压工具"
STAGING_NAME = ".autounzip_staging"


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("820x660")
        self.root.minsize(760, 600)

        self.config_data: Config = load_config()
        self.pipeline: Pipeline | None = None
        self.worker: threading.Thread | None = None
        self.kernel_ok: bool = True
        self.log_path: Path | None = None

        self.source_var = tk.StringVar()
        self.pw1_var = tk.StringVar()
        self.pw2_var = tk.StringVar()
        self.remember_var = tk.BooleanVar(value=self.config_data.remember_password)
        self.outdir_var = tk.StringVar()
        self.always_outdir_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="等待选择压缩包")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.show_pw_var = tk.BooleanVar(value=False)

        self._build_ui()
        self._restore_config()

        self.log_path = logging_setup.setup_logging(self._append_log_threadsafe)
        logging_setup.log(f"日志文件：{self.log_path}")
        logging_setup.log(f"系统：{os.name} / Python {os.sys.version.split()[0]}")
        self._detect_kernel()

    # ------------------------------------------------------------ 界面搭建

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)

        row = 0
        ttk.Label(main, text="压缩包（选 .001 或任意一卷）").grid(
            row=row, column=0, sticky="w", **pad
        )
        ttk.Entry(main, textvariable=self.source_var, state="readonly").grid(
            row=row, column=1, sticky="ew", **pad
        )
        ttk.Button(main, text="选择…", command=self._pick_source).grid(
            row=row, column=2, **pad
        )

        row += 1
        ttk.Label(main, text="第一层密码").grid(row=row, column=0, sticky="w", **pad)
        self.pw1_entry = ttk.Entry(main, textvariable=self.pw1_var, show="*")
        self.pw1_entry.grid(row=row, column=1, sticky="ew", **pad)
        ttk.Checkbutton(
            main, text="显示密码", variable=self.show_pw_var, command=self._toggle_pw
        ).grid(row=row, column=2, sticky="w", **pad)

        row += 1
        ttk.Label(main, text="第二层密码").grid(row=row, column=0, sticky="w", **pad)
        self.pw2_entry = ttk.Entry(main, textvariable=self.pw2_var, show="*")
        self.pw2_entry.grid(row=row, column=1, sticky="ew", **pad)
        ttk.Label(main, text="留空则与第一层相同", foreground="#666").grid(
            row=row, column=2, sticky="w", **pad
        )

        row += 1
        ttk.Checkbutton(
            main, text="记住密码（本机加密保存）", variable=self.remember_var
        ).grid(row=row, column=1, sticky="w", **pad)

        row += 1
        ttk.Label(main, text="输出目录").grid(row=row, column=0, sticky="w", **pad)
        ttk.Entry(main, textvariable=self.outdir_var).grid(
            row=row, column=1, sticky="ew", **pad
        )
        ttk.Button(main, text="选择…", command=self._pick_outdir).grid(
            row=row, column=2, **pad
        )

        row += 1
        ttk.Checkbutton(
            main, text="以后都用这个目录", variable=self.always_outdir_var
        ).grid(row=row, column=1, sticky="w", **pad)

        row += 1
        self.start_btn = ttk.Button(main, text="开始解压", command=self._start)
        self.start_btn.grid(row=row, column=0, columnspan=2, sticky="ew", **pad)

        self.delete_btn = ttk.Button(
            main, text="删除源文件和中间文件", command=self._cleanup, state="disabled"
        )
        self.delete_btn.grid(row=row, column=2, sticky="ew", **pad)

        row += 1
        self.progress = ttk.Progressbar(
            main, mode="determinate", maximum=100, variable=self.progress_var
        )
        self.progress.grid(row=row, column=0, columnspan=3, sticky="ew", **pad)

        row += 1
        ttk.Label(main, textvariable=self.status_var, foreground="#0a5").grid(
            row=row, column=0, columnspan=3, sticky="w", **pad
        )

        row += 1
        log_frame = ttk.LabelFrame(main, text="运行日志", padding=6)
        log_frame.grid(row=row, column=0, columnspan=3, sticky="nsew", **pad)
        main.rowconfigure(row, weight=1)
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log_text = tk.Text(log_frame, wrap="word", height=14, state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)

        row += 1
        bottom = ttk.Frame(main)
        bottom.grid(row=row, column=0, columnspan=3, sticky="ew", **pad)
        ttk.Button(bottom, text="打开日志文件夹", command=self._open_log_dir).pack(
            side="left"
        )
        ttk.Button(bottom, text="打开输出目录", command=self._open_outdir).pack(
            side="left", padx=8
        )
        ttk.Button(bottom, text="退出", command=self._on_close).pack(side="right")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _restore_config(self) -> None:
        if self.config_data.default_output_dir:
            self.outdir_var.set(str(self.config_data.default_output_dir))

        if self.config_data.remember_password:
            pw1, pw2 = load_passwords(self.config_data)
            self.pw1_var.set(pw1)
            self.pw2_var.set(pw2)
            if pw1:
                logging_setup.log("已载入上次记住的密码")

        self._restore_handoff()

    def _restore_handoff(self) -> None:
        """记录当前权限状态。"""
        try:
            import ctypes

            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # noqa: BLE001
            is_admin = False
        logging_setup.log("权限：管理员" if is_admin else "权限：普通用户")

    def _detect_kernel(self) -> None:
        """启动时确认解压内核可用。

        只依赖内置的 7z.exe。找不到就明确报出来并禁用「开始解压」，
        不要让用户点了半天才失败。
        """
        try:
            from core.archiver import find_seven_zip

            exe = find_seven_zip()
            if exe:
                logging_setup.log(f"解压内核：{exe}")
                self.kernel_ok = True
            else:
                self.kernel_ok = False
                logging_setup.log("找不到 7z.exe，无法解压")
                messagebox.showerror(
                    "缺少解压组件",
                    "找不到 7z.exe，程序无法解压。\n\n"
                    "它通常位于程序目录的 _internal 文件夹里。请检查：\n"
                    "  • _internal\\7z.exe 和 _internal\\7z.dll 是否还在\n"
                    "  • 是否被安全软件隔离（查看隔离区并恢复）\n"
                    "  • 解压安装包时是否漏掉了 _internal 文件夹\n\n"
                    "恢复后重新打开本程序即可。",
                )
                self.start_btn.configure(state="disabled")
        except Exception as exc:  # noqa: BLE001
            self.kernel_ok = False
            logging_setup.log(f"内核检测失败：{exc}")

        self._report_privilege()

    def _report_privilege(self) -> None:
        """记录当前权限状态。

        绝大多数情况下普通权限就够用：默认下载目录对当前用户是可写的。
        只有当压缩包放在系统保护目录（如 C:\\Program Files）时才会遇到
        写入问题，那时日志里的「权限」一行和后面的失败信息能帮助定位。
        """
        try:
            import ctypes

            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # noqa: BLE001
            is_admin = False

        self.is_admin = is_admin
        if is_admin:
            logging_setup.log("权限：管理员")
        else:
            logging_setup.log("权限：普通用户")

    # ------------------------------------------------------------ 交互

    def _toggle_pw(self) -> None:
        char = "" if self.show_pw_var.get() else "*"
        self.pw1_entry.configure(show=char)
        self.pw2_entry.configure(show=char)

    def _pick_source(self) -> None:
        path = filedialog.askopenfilename(
            title="选择压缩包（.001 或任意一卷）",
            filetypes=[
                ("压缩包", "*.001 *.7z *.rar *.zip *.part*"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return

        self.source_var.set(path)
        source = Path(path)
        volumes = discover(source)
        logging_setup.log(f"已选择：{source.name}（同组 {len(volumes)} 个文件）")

        if not self.outdir_var.get().strip():
            self.outdir_var.set(str(source.parent / "解压完成"))

    def _pick_outdir(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.outdir_var.set(path)

    def _open_log_dir(self) -> None:
        logging_setup.LOG_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(logging_setup.LOG_DIR)  # noqa: S606

    def _open_outdir(self) -> None:
        target = Path(self.outdir_var.get().strip() or ".")
        if target.is_dir():
            os.startfile(target)  # noqa: S606
        else:
            messagebox.showinfo("提示", f"目录还不存在：{target}")

    # ------------------------------------------------------------ 执行

    def _start(self) -> None:
        if self.worker and self.worker.is_alive():
            return

        source_text = self.source_var.get().strip()
        if not source_text:
            messagebox.showwarning("提示", "请先选择压缩包")
            return

        source = Path(source_text)
        if not source.is_file():
            messagebox.showerror("错误", f"文件不存在：\n{source}")
            return

        outdir_text = self.outdir_var.get().strip()
        if not outdir_text:
            messagebox.showwarning("提示", "请填写输出目录")
            return

        outdir = Path(outdir_text)
        pw1 = self.pw1_var.get()
        pw2 = self.pw2_var.get()

        if not pw1:
            if not messagebox.askyesno("确认", "第一层密码为空，确定继续吗？"):
                return

        self._save_config(pw1, pw2)

        self.start_btn.configure(state="disabled", text="解压中…")
        self.delete_btn.configure(state="disabled")
        self.progress_var.set(0)
        self._set_status("正在解压…")

        self.worker = threading.Thread(
            target=self._run_pipeline, args=(source, pw1, pw2, outdir), daemon=True
        )
        self.worker.start()

    def _run_pipeline(self, source: Path, pw1: str, pw2: str, outdir: Path) -> None:
        try:
            pipeline = Pipeline(logging_setup.log)
            pipeline.progress_callback = self._set_progress_threadsafe
            self.pipeline = pipeline
            pipeline.start(source, pw1, pw2, outdir)
        except Exception as exc:  # noqa: BLE001
            import traceback

            logging_setup.log(f"未预期的错误：{exc}")
            logging_setup.log(traceback.format_exc())
            self._after_pipeline()
            self._ui_threadsafe(self._on_unexpected_error, exc)
            return

        self._after_pipeline()
        self._ui_threadsafe(self._on_finished)

    def _after_pipeline(self) -> None:
        self._ui_threadsafe(
            lambda: self.start_btn.configure(state="normal", text="开始解压")
        )

    def _on_finished(self) -> None:
        p = self.pipeline
        if p is None:
            return

        if p.stage == Stage.DONE:
            # 解压成功时进度条必须走满。7z 的输出不一定到 100%，
            # 这里以最终状态为准强制补上，避免停在半路。
            self.progress_var.set(100)
            self._set_status(f"解压成功：{len(p.outputs)} 个文件")
            self.delete_btn.configure(state="normal")

            if p.output_fallback:
                messagebox.showwarning(
                    "解压成功（位置已更改）",
                    f"解压完成，本次解出 {len(p.outputs)} 个文件。\n\n"
                    f"⚠ 你指定的位置无法写入，文件实际保存在：\n"
                    f"{p.output_dir}\n\n"
                    "这是因为该文件夹需要管理员权限。\n"
                    "如需解到原位置，请右键 AutoUnzip.exe →"
                    "「以管理员身份运行」后重试。",
                )
            else:
                messagebox.showinfo(
                    "解压成功",
                    f"已完成两层解压。\n\n输出目录：\n{p.output_dir}\n\n"
                    f"本次解出 {len(p.outputs)} 个文件。\n\n"
                    "如果不再需要源压缩包，可以点「删除源文件和中间文件」。",
                )

        elif p.stage == Stage.AWAIT_CHOICE:
            self._set_status("发现多个内层压缩包，请选择")
            self._ask_choice(p)

        elif p.stage == Stage.STAGE2:
            self._set_status("第二层密码错误，可重试")
            self._ask_retry(p)

        elif p.stage == Stage.FAILED:
            # 失败时归零，让用户一眼看出这次没有完成
            self.progress_var.set(0)
            self._set_status(f"失败：{p.failure_reason}")
            self._handle_failure(p)

    def _handle_failure(self, p: Pipeline) -> None:
        """失败时告诉用户真实原因，并给出可行的下一步。

        写文件的失败有一类特殊原因：程序所在的文件夹被打了
        `Low Integrity` 标签（Mandatory Integrity Control），此时进程
        以低完整性运行，即使 ACL 显示完全控制也写不进普通目录。
        这一点无法在程序内部修复，只能提示换位置运行——所以这里
        直接给建议，不提供「提权重试」这种只治标的手段。
        """
        reason = p.failure_reason or ""

        write_blocked = any(
            keyword in reason
            for keyword in ("暂存", "写入", "允许写入", "输出目录")
        )

        if not write_blocked:
            messagebox.showerror("解压失败", reason)
            return

        messagebox.showerror(
            "无法写入",
            f"{reason}\n\n"
            "如果目标文件夹看起来有完全控制权限，却仍然写不进去，\n"
            "很可能是程序所在的位置带了「低完整性」标签。\n\n"
            "解决办法：把 AutoUnzip.exe 和 _internal 文件夹\n"
            "复制到桌面或下载目录，从那里运行。",
        )

    def _ask_choice(self, p: Pipeline) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("选择要解压的内层包")
        dlg.geometry("620x340")
        dlg.transient(self.root)
        dlg.grab_set()

        ttk.Label(
            dlg,
            text="第一次解压得到多个压缩包。请选择要解压哪一个：",
            padding=10,
        ).pack(anchor="w")

        frame = ttk.Frame(dlg, padding=(10, 0))
        frame.pack(fill="both", expand=True)
        listbox = tk.Listbox(frame, height=9)
        listbox.pack(side="left", fill="both", expand=True)

        scroll = ttk.Scrollbar(frame, command=listbox.yview)
        scroll.pack(side="right", fill="y")
        listbox.configure(yscrollcommand=scroll.set)

        for cand in p.candidates:
            listbox.insert("end", f"{cand.path.name}    [{cand.fmt}]  {cand.size_text}")
        listbox.selection_set(0)

        def confirm() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            dlg.grab_release()
            dlg.destroy()
            index = selection[0]
            self.start_btn.configure(state="disabled", text="解压中…")
            self._set_status("正在解压第二层…")
            threading.Thread(
                target=self._run_choice, args=(p, index), daemon=True
            ).start()

        ttk.Button(dlg, text="用这个解压", command=confirm).pack(pady=10)

    def _run_choice(self, p: Pipeline, index: int) -> None:
        try:
            p.choose_candidate(index)
        except Exception as exc:  # noqa: BLE001
            logging_setup.log(f"选择后解压出错：{exc}")
        self._ui_threadsafe(lambda: self.start_btn.configure(state="normal", text="开始解压"))
        self._ui_threadsafe(self._on_finished)

    def _ask_retry(self, p: Pipeline) -> None:
        new_pw = simpledialog.askstring(
            "第二层密码错误",
            "第二层密码不正确。\n\n请输入第二层密码重试"
            "（只重解第二层，不会重跑第一层）：",
            show="*",
            parent=self.root,
        )
        if new_pw is None:
            self._set_status("已取消重试（暂存区保留，可再次点击开始）")
            return

        self.pw2_var.set(new_pw)
        self.start_btn.configure(state="disabled", text="解压中…")
        self._set_status("正在重试第二层…")

        def work() -> None:
            try:
                p.retry_stage2(new_pw)
            except Exception as exc:  # noqa: BLE001
                logging_setup.log(f"重试出错：{exc}")
            self._ui_threadsafe(
                lambda: self.start_btn.configure(state="normal", text="开始解压")
            )
            self._ui_threadsafe(self._on_finished)

        threading.Thread(target=work, daemon=True).start()

    def _on_unexpected_error(self, exc: Exception) -> None:
        self._set_status(f"出错：{exc}")
        messagebox.showerror("出错", f"程序遇到未预期的问题：\n{exc}\n\n详情见日志文件。")

    def _cleanup(self) -> None:
        p = self.pipeline
        if p is None or p.stage != Stage.DONE:
            messagebox.showinfo("提示", "只有解压成功后才能删除源文件")
            return

        pending = [f for f in p.source_files if f.exists()]
        staging_files = []
        if p.staging_dir.is_dir():
            staging_files = [f for f in p.staging_dir.rglob("*") if f.is_file()]

        total_files = len(pending) + len(staging_files)
        total_bytes = 0
        for f in pending + staging_files:
            try:
                total_bytes += f.stat().st_size
            except OSError:
                pass
        size_text = f"{total_bytes / 1048576:.1f} MB"

        if not messagebox.askyesno(
            "确认删除",
            f"即将删除 {total_files} 个文件（约 {size_text}）：\n\n"
            f"• 源分片 {len(pending)} 个\n"
            f"• 中间文件 {len(staging_files)} 个\n\n"
            f"已解出的成品在：\n{p.output_dir}\n\n"
            "此操作不可撤销，确定继续吗？",
        ):
            return

        removed, errors = p.cleanup_sources()
        if errors:
            messagebox.showwarning(
                "部分删除失败", f"已删除 {removed} 个文件，但有 {len(errors)} 个问题：\n\n"
                + "\n".join(errors[:8])
            )
        else:
            self.delete_btn.configure(state="disabled")
            self._set_status(f"已删除 {removed} 个文件")
            messagebox.showinfo("完成", f"已删除 {removed} 个文件。")

    def _save_config(self, pw1: str, pw2: str) -> None:
        try:
            cfg = self.config_data
            cfg.remember_password = self.remember_var.get()
            if self.always_outdir_var.get():
                cfg.default_output_dir = Path(self.outdir_var.get().strip())
            elif self.outdir_var.get().strip():
                cfg.default_output_dir = Path(self.outdir_var.get().strip())
            save_config(cfg, password_1=pw1, password_2=pw2)
            logging_setup.log("配置已保存")
        except Exception as exc:  # noqa: BLE001
            logging_setup.log(f"配置保存失败（不影响解压）：{exc}")

    # ------------------------------------------------------------ 线程安全

    def _ui_threadsafe(self, func, *args) -> None:
        """把调用排到主线程执行。

        窗口可能已经销毁（用户点了关闭、或解压线程还没结束），此时
        `after` 会失败，必须吞掉——否则后台线程会抛出无关的异常。
        """
        try:
            self.root.after(0, lambda: self._safe_call(func, *args))
        except (tk.TclError, RuntimeError):
            pass

    def _safe_call(self, func, *args) -> None:
        try:
            func(*args)
        except tk.TclError:
            # 控件已销毁，忽略
            pass

    def _append_log_threadsafe(self, line: str) -> None:
        self._ui_threadsafe(self._append_log, line)

    def _append_log(self, line: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_progress_threadsafe(self, percent: int) -> None:
        self._ui_threadsafe(self.progress_var.set, percent)

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(
                "确认退出", "解压仍在进行，退出会中断它。确定要退出吗？"
            ):
                return
        # 先停日志回调，避免关闭过程中还在往已销毁的控件写
        logging_setup.reset()
        self.worker = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main() -> None:
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    MainWindow(root)
    root.mainloop()
