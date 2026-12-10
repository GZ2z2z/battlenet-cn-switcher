from __future__ import annotations

import json
import winreg
from pathlib import Path

from bnet_switcher.registry_state import (
    _decode_reg_value,
    _encode_reg_value,
    compute_session_fingerprint,
    load_registry_snapshot,
)


def test_encode_decode_binary_and_scalar() -> None:
    raw_bytes = b"\x01\x02\x00\xffDPAPI_TEST"
    enc_bin = _encode_reg_value(raw_bytes, winreg.REG_BINARY)
    val_bin, t_bin = _decode_reg_value(enc_bin)
    assert t_bin == winreg.REG_BINARY
    assert val_bin == raw_bytes

    enc_str = _encode_reg_value("hello", winreg.REG_SZ)
    val_str, t_str = _decode_reg_value(enc_str)
    assert t_str == winreg.REG_SZ
    assert val_str == "hello"

    enc_dword = _encode_reg_value(42, winreg.REG_DWORD)
    val_dword, t_dword = _decode_reg_value(enc_dword)
    assert t_dword == winreg.REG_DWORD
    assert val_dword == 42


def test_compute_session_fingerprint_empty_and_stable() -> None:
    assert compute_session_fingerprint({"UnifiedAuth": {}, "Identity": {}}) == ""

    snap_a = {
        "UnifiedAuth": {"AF4D730B": {"type": winreg.REG_BINARY, "value": "AQID"}},
        "Identity": {"Identity": {"type": winreg.REG_BINARY, "value": "BAUG"}},
    }
    snap_b = {
        "Identity": {"Identity": {"type": winreg.REG_BINARY, "value": "BAUG"}},
        "UnifiedAuth": {"AF4D730B": {"type": winreg.REG_BINARY, "value": "AQID"}},
    }
    fp_a = compute_session_fingerprint(snap_a)
    fp_b = compute_session_fingerprint(snap_b)
    assert len(fp_a) == 16
    assert fp_a == fp_b


def test_load_registry_snapshot_roundtrip(tmp_path: Path) -> None:
    snap = {
        "UnifiedAuth": {"K1": {"type": winreg.REG_BINARY, "value": "AAEC"}},
        "Identity": {},
        "EncryptionKey": {"CacheDatabase": {"type": winreg.REG_BINARY, "value": "AwQF"}},
    }
    p = tmp_path / "registry.json"
    p.write_text(json.dumps(snap), encoding="utf-8")
    loaded = load_registry_snapshot(p)
    assert loaded == snap
