"""配对：哪几台 iPad 可以和这台 Mac 同步。

配对一次之后，iPad 每个请求都带着这里给它的密钥。发密钥只有一种办法：Mac 上打开连接面板，面板上显示二维码
和 6 位配对码，iPad 扫了或者输对了。码只在面板开着时有效，换一次面板换一个。

密钥只存摘要，放在配置文件旁边，不放在白板的存储目录里：那个目录可能在 iCloud、外置盘上，会到别的电脑去。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from inksync import models as core_models
from inksync.storage import atomic_write

log = logging.getLogger(__name__)

CODE_LIFE = 5 * 60.0
WRONG_CODES = 5
ASK_EVERY = 60.0  # iPad 请求配对时，Mac 上最多隔这么久弹一次面板
NAME_MAX = 40
SYNCED_EVERY = 60.0  # 「上次同步」多久写一次盘
SCHEME = "Whiteboard "
# 两边怎么同步的版本。改了两边合不上的才加一
PROTOCOL = 1


class NotPaired(Exception):
    """没有配成。``reason``：``wrong`` 码不对，``over`` 码作废了。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _clean(name: Any) -> str:
    return " ".join(name.split())[:NAME_MAX] if isinstance(name, str) else ""


class Pairing:
    def __init__(self, path: Path, now: Callable[[], float] = time.time):
        self.path, self._now = path, now
        self.devices: List[Dict[str, Any]] = []
        self._code: Optional[Dict[str, Any]] = None
        self._asked_at = 0.0
        self._written_at = 0.0
        try:
            raw = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:  # 忽略：还没有配对过
            return
        except (OSError, ValueError) as exc:
            log.error("pairing.Pairing：%s 读不出来，配对过的设备要重新配对：%s", path, exc)
            return
        listed = raw.get("devices") if isinstance(raw, dict) else None
        if not isinstance(listed, list):
            log.error("pairing.Pairing：%s 不是设备名单，配对过的设备要重新配对", path)
            return
        for one in listed:
            if isinstance(one, dict) and all(isinstance(one.get(key), str) for key in ("id", "name", "key")):
                self.devices.append({"paired": 0.0, "synced": 0.0, **one})

    def _save(self) -> None:
        self._written_at = self._now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps({"devices": self.devices}, ensure_ascii=False).encode("utf-8"))
        self.path.chmod(0o600)

    # -------------------------------------------------------- 码

    def open(self) -> Dict[str, Any]:
        """打开了连接面板：换一个新码。"""
        self._code = {
            "id": secrets.token_hex(4),
            "secret": secrets.token_urlsafe(18),
            "code": f"{secrets.randbelow(10**6):06d}",
            "until": self._now() + CODE_LIFE,
            "wrong": 0,
        }
        return {key: self._code[key] for key in ("id", "secret", "code")} | {"life": CODE_LIFE}

    def close(self, code_id: str) -> None:
        """关上了面板。``code_id`` 不是现在这个的不管：另一个窗口又打开了。"""
        if self._code is not None and self._code["id"] == code_id:
            self._code = None

    @property
    def showing(self) -> bool:
        return self._code is not None and self._now() < self._code["until"]

    def may_ask(self) -> bool:
        """iPad 请求配对，要不要在 Mac 上弹面板。同网的人不能反复弹。"""
        if self._now() - self._asked_at < ASK_EVERY:
            return False
        self._asked_at = self._now()
        return True

    def claim(self, given: str, device_id: str, name: str) -> Tuple[Dict[str, Any], str]:
        """用二维码里的密语或者配对码换一把密钥。返回 ``(设备, 密钥)``。"""
        if not self.showing:
            raise NotPaired("over")
        code = self._code
        assert code is not None
        given = "".join(given.split())
        if not any(hmac.compare_digest(given.encode(), code[key].encode()) for key in ("secret", "code")):
            code["wrong"] += 1
            if code["wrong"] >= WRONG_CODES:
                self._code = None
                raise NotPaired("over")
            raise NotPaired("wrong")
        key = secrets.token_urlsafe(32)
        old = self.find(device_id)
        device = {
            "id": device_id,
            "name": old["name"] if old else self._free_name(_clean(name) or "iPad"),
            "key": _digest(key),
            "paired": self._now(),
            "synced": 0.0,
        }
        before = self.devices
        self.devices = [*(one for one in before if one is not old), device]
        try:
            self._save()
        except OSError:
            self.devices = before
            raise
        self._code = None
        log.info("pairing.claim：已和 %s（%s）配对", device["name"], device_id)
        return device, key

    def _free_name(self, name: str) -> str:
        taken = {one["name"] for one in self.devices}
        number = 2
        free = name
        while free in taken:
            free, number = f"{name} {number}", number + 1
        return free

    # -------------------------------------------------------- 设备

    def find(self, device_id: str) -> Optional[Dict[str, Any]]:
        return next((one for one in self.devices if one["id"] == device_id), None)

    def of(self, header: str) -> Optional[str]:
        """请求的 ``Authorization`` 头是哪台设备的；没有、不对返回 None。"""
        if not header.startswith(SCHEME):
            return None
        device_id, _, key = header[len(SCHEME) :].partition(".")
        device = self.find(device_id)
        return device_id if device and hmac.compare_digest(device["key"], _digest(key)) else None

    def synced(self, device_id: str) -> None:
        device = self.find(device_id)
        if device is None:
            return
        first = not device["synced"]
        device["synced"] = self._now()
        if first or self._now() - self._written_at >= SYNCED_EVERY:
            try:
                self._save()
            except OSError as exc:
                log.warning("pairing.synced：%s 存不下：%s", self.path, exc)

    def rename(self, device_id: str, name: str) -> bool:
        device, name = self.find(device_id), _clean(name)
        if device is None or not name:
            return False
        device["name"] = name
        self._save()
        return True

    def remove(self, device_id: str) -> bool:
        device = self.find(device_id)
        if device is None:
            return False
        self.devices.remove(device)
        log.info("pairing.remove：移除了 %s（%s）", device["name"], device_id)
        self._save()
        return True

    def listing(self) -> List[Dict[str, Any]]:
        """给 Mac 的界面看的，不含密钥。"""
        return [{key: one[key] for key in ("id", "name", "synced")} for one in self.devices]


def authorization(device_id: str, key: str) -> str:
    """配对过的设备每个请求带的 ``Authorization`` 头。"""
    return f"{SCHEME}{device_id}.{key}"


def is_device_id(raw: Any) -> bool:
    return isinstance(raw, str) and core_models.is_board_id(raw)
