"""配置读写与密码存储。

密码**不存明文**。Windows 上用 DPAPI（`CryptProtectData`）加密后存 base64，
密文只能被同一台机器的同一个用户解开——即使配置文件被拷走也读不出密码。

DPAPI 不可用时（非 Windows、或调用失败）优雅降级为「不记忆密码」，
绝不让配置问题导致程序打不开。
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "AutoUnzip"

CONFIG_PATH: Path = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME / "config.json"
LOG_DIR: Path = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME / "logs"


@dataclass
class Config:
    default_output_dir: Path | None = None
    remember_password: bool = False
    password_1_enc: str | None = None
    password_2_enc: str | None = None
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------- DPAPI


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _make_blob(data: bytes) -> _DataBlob:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def _blob_bytes(blob: _DataBlob) -> bytes:
    return ctypes.string_at(blob.pbData, blob.cbData)


def protect(plaintext: str) -> str:
    """用 DPAPI 加密，返回 base64 字符串。失败时返回空串。"""
    if not plaintext:
        return ""
    if not _dpapi_available():
        return ""

    try:
        data = plaintext.encode("utf-8")
        blob_in = _make_blob(data)
        blob_out = _DataBlob()
        crypt32 = ctypes.windll.crypt32
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            0,
            ctypes.byref(blob_out),
        )
        if not ok:
            return ""
        try:
            encrypted = _blob_bytes(blob_out)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        return base64.b64encode(encrypted).decode("ascii")
    except Exception:  # noqa: BLE001 - 任何失败都降级
        return ""


def unprotect(blob: str) -> str | None:
    """解开 DPAPI 密文。任何失败都返回 None，不抛异常。"""
    if not blob:
        return None
    if not _dpapi_available():
        return None

    try:
        raw = base64.b64decode(blob)
    except (ValueError, TypeError):
        return None

    try:
        blob_in = _make_blob(raw)
        blob_out = _DataBlob()
        crypt32 = ctypes.windll.crypt32
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            0,
            ctypes.byref(blob_out),
        )
        if not ok:
            return None
        try:
            decrypted = _blob_bytes(blob_out)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        return decrypted.decode("utf-8")
    except Exception:  # noqa: BLE001
        return None


def _dpapi_available() -> bool:
    return os.name == "nt" and hasattr(ctypes, "windll")


# ---------------------------------------------------------------- 读写


def load_config() -> Config:
    """读配置。文件不存在或损坏都返回默认值，绝不抛异常。"""
    try:
        raw = CONFIG_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return Config()

    if not isinstance(data, dict):
        return Config()

    out_dir = data.get("default_output_dir")
    return Config(
        default_output_dir=Path(out_dir) if isinstance(out_dir, str) and out_dir else None,
        remember_password=data.get("remember_password") is True,
        password_1_enc=data.get("password_1_enc"),
        password_2_enc=data.get("password_2_enc"),
    )


def save_config(cfg: Config, password_1: str = "", password_2: str = "") -> None:
    """写配置。`remember_password` 为假时不写入任何密码字段。"""
    cfg.remember_password = bool(cfg.remember_password)

    if cfg.remember_password:
        cfg.password_1_enc = protect(password_1) or None
        cfg.password_2_enc = protect(password_2) or None
    else:
        cfg.password_1_enc = None
        cfg.password_2_enc = None

    data = {
        "default_output_dir": str(cfg.default_output_dir) if cfg.default_output_dir else None,
        "remember_password": cfg.remember_password,
        "password_1_enc": cfg.password_1_enc,
        "password_2_enc": cfg.password_2_enc,
    }

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CONFIG_PATH.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(CONFIG_PATH)
    finally:
        temporary.unlink(missing_ok=True)


def load_passwords(cfg: Config) -> tuple[str, str]:
    """取回记住的密码。解不开就返回空串。"""
    if not cfg.remember_password:
        return "", ""
    pw1 = unprotect(cfg.password_1_enc or "") or ""
    pw2 = unprotect(cfg.password_2_enc or "") or ""
    return pw1, pw2
