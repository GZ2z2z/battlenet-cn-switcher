from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class OverlayAnchor:
    """Relative position of the floating pill button anchored to Battle.net top-right."""

    offset_from_right: int = 370
    offset_from_top: int = 8
    enabled: bool = True

    @classmethod
    def default(cls) -> OverlayAnchor:
        return cls(offset_from_right=370, offset_from_top=8, enabled=True)


@dataclass
class AppSettings:
    """Persistent application settings."""

    battlenet_exe_path: str = ""
    bind_exit_with_battlenet: bool = True
    auto_launch_battlenet_on_start: bool = True
    game_running_policy: str = "ask"  # "ask" | "keep_game" | "close_game"
    auto_sync_before_switch: bool = True
    first_run_initialized: bool = False
    overlay_anchor: OverlayAnchor = field(default_factory=OverlayAnchor)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppSettings:
        anchor_raw = data.get("overlay_anchor") or {}
        anchor = OverlayAnchor(
            offset_from_right=int(anchor_raw.get("offset_from_right", 370)),
            offset_from_top=int(anchor_raw.get("offset_from_top", 8)),
            enabled=bool(anchor_raw.get("enabled", True)),
        )
        return cls(
            battlenet_exe_path=str(data.get("battlenet_exe_path", "")),
            bind_exit_with_battlenet=bool(data.get("bind_exit_with_battlenet", True)),
            auto_launch_battlenet_on_start=bool(data.get("auto_launch_battlenet_on_start", True)),
            game_running_policy=str(data.get("game_running_policy", "ask")),
            auto_sync_before_switch=bool(data.get("auto_sync_before_switch", True)),
            first_run_initialized=bool(data.get("first_run_initialized", False)),
            overlay_anchor=anchor,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AccountProfile:
    """Metadata for a single saved Battle.net CN account snapshot."""

    profile_id: str
    alias: str
    battletag: str = ""
    account_hint: str = ""
    note: str = ""
    session_fingerprint: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    last_used_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    order: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AccountProfile:
        return cls(
            profile_id=str(data["profile_id"]),
            alias=str(data.get("alias") or data["profile_id"]),
            battletag=str(data.get("battletag", "")),
            account_hint=str(data.get("account_hint", "")),
            note=str(data.get("note", "")),
            session_fingerprint=str(data.get("session_fingerprint", "")),
            created_at=str(data.get("created_at", "")),
            last_used_at=str(data.get("last_used_at", "")),
            order=int(data.get("order", 0)),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def display_title(self) -> str:
        title, sub = self.card_labels()
        return f"{title} ({sub})" if sub else title

    @property
    def pill_title(self) -> str:
        if self.battletag and (not self.alias or self.alias == self.account_hint):
            return self.battletag
        return self.alias or self.battletag or self.profile_id

    def card_labels(self) -> tuple[str, str]:
        """Return (primary_title, non_duplicated_subtitle) for UI cards and lists."""
        if self.battletag and self.alias == self.account_hint:
            primary = self.battletag
            extras = [x for x in (self.account_hint,) if x and x != primary]
        else:
            primary = self.alias or self.battletag or self.account_hint or self.profile_id
            extras = [
                x
                for x in (self.battletag, self.account_hint)
                if x and x != primary
            ]
        return primary, " · ".join(dict.fromkeys(extras))
