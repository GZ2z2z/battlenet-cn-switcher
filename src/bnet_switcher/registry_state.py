from __future__ import annotations

import base64
import hashlib
import json
import winreg
from pathlib import Path
from typing import Any

BNET_REG_BASE = r"Software\Blizzard Entertainment\Battle.net"
AUTH_SUBKEYS = ("UnifiedAuth", "Identity", "EncryptionKey")


def _encode_reg_value(val: Any, reg_type: int) -> dict[str, Any]:
    if reg_type == winreg.REG_BINARY and isinstance(val, (bytes, bytearray)):
        encoded: Any = base64.b64encode(bytes(val)).decode("ascii")
    elif reg_type == winreg.REG_MULTI_SZ and isinstance(val, list):
        encoded = list(val)
    else:
        encoded = val
    return {"type": reg_type, "value": encoded}


def _decode_reg_value(entry: dict[str, Any]) -> tuple[Any, int]:
    reg_type = int(entry["type"])
    raw = entry["value"]
    if reg_type == winreg.REG_BINARY and isinstance(raw, str):
        return base64.b64decode(raw.encode("ascii")), reg_type
    return raw, reg_type


def export_auth_registry(subkeys: tuple[str, ...] = AUTH_SUBKEYS) -> dict[str, dict[str, dict[str, Any]]]:
    """Read Battle.net auth/encryption subkeys from HKCU into a JSON-serializable dict."""
    snapshot: dict[str, dict[str, dict[str, Any]]] = {}
    for sub in subkeys:
        full_path = f"{BNET_REG_BASE}\\{sub}"
        values: dict[str, dict[str, Any]] = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, full_path, 0, winreg.KEY_READ) as key:
                _, num_values, _ = winreg.QueryInfoKey(key)
                for idx in range(num_values):
                    name, val, reg_type = winreg.EnumValue(key, idx)
                    values[name] = _encode_reg_value(val, reg_type)
        except FileNotFoundError:
            pass
        snapshot[sub] = values
    return snapshot


def import_auth_registry(snapshot: dict[str, dict[str, dict[str, Any]]]) -> None:
    """Restore Battle.net auth/encryption subkeys into HKCU, replacing existing values."""
    for sub in AUTH_SUBKEYS:
        full_path = f"{BNET_REG_BASE}\\{sub}"
        _clear_subkey_values(full_path)
        entries = snapshot.get(sub) or {}
        if not entries:
            continue
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, full_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ
        ) as key:
            for name, entry in entries.items():
                val, reg_type = _decode_reg_value(entry)
                winreg.SetValueEx(key, name, 0, reg_type, val)


def clear_auth_registry(subkeys: tuple[str, ...] = ("UnifiedAuth", "Identity")) -> None:
    """Clear active login session registry values while preserving non-auth settings."""
    for sub in subkeys:
        _clear_subkey_values(f"{BNET_REG_BASE}\\{sub}")


def _clear_subkey_values(full_path: str) -> None:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, full_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        ) as key:
            _, num_values, _ = winreg.QueryInfoKey(key)
            names = [winreg.EnumValue(key, i)[0] for i in range(num_values)]
            for name in names:
                winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def compute_session_fingerprint(snapshot: dict[str, dict[str, dict[str, Any]]] | None = None) -> str:
    """Return a stable SHA-256 fingerprint of the current UnifiedAuth/Identity tokens."""
    data = snapshot if snapshot is not None else export_auth_registry(("UnifiedAuth", "Identity"))
    if not data.get("UnifiedAuth") and not data.get("Identity"):
        return ""
    canonical = json.dumps(
        {"UnifiedAuth": data.get("UnifiedAuth", {}), "Identity": data.get("Identity", {})},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def save_registry_snapshot(dest_file: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Export auth registry and save to JSON file."""
    data = export_auth_registry()
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    dest_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data


def load_registry_snapshot(src_file: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Load auth registry snapshot from JSON file."""
    return json.loads(src_file.read_text(encoding="utf-8"))
