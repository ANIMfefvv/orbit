"""加速项目（域名目录）：projects.json 的数据模型、默认域名分组与连接策略匹配。"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from dataclasses import asdict, dataclass

from . import config

HOST_RE = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


def is_valid_host(host: str) -> bool:
    return bool(HOST_RE.match((host or "").strip().lower()))


@dataclass
class DomainItem:
    match: str
    enabled: bool = True
    tls_sni: object = True  # True / False / "sni.example.com"
    ignore_cert: bool = False
    forward: str = ""  # "host:port"
    ip: str = ""
    port: int = 0
    status: int = 0
    body: str = ""
    note: str = ""
    group: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict, group: str = "") -> "DomainItem":
        return cls(
            match=str(raw.get("match") or raw.get("name") or "").strip().lower(),
            enabled=bool(raw.get("enabled", True)),
            tls_sni=raw.get("tls_sni", True),
            ignore_cert=bool(raw.get("ignore_cert", False)),
            forward=str(raw.get("forward") or ""),
            ip=str(raw.get("ip") or ""),
            port=int(raw.get("port") or 0),
            status=int(raw.get("status") or 0),
            body=str(raw.get("body") or ""),
            note=str(raw.get("note") or ""),
            group=group or str(raw.get("group") or ""),
        )


def default_groups() -> list[dict]:
    groups: list[dict] = []
    for name, hosts in config.DOMAIN_GROUPS:
        items = []
        for h in hosts:
            rule = config.DOMAIN_RULES.get(h, config.DEFAULT_RULE)
            items.append(
                DomainItem(
                    match=h,
                    tls_sni=rule.tls_sni,
                    ignore_cert=rule.ignore_cert,
                    forward=rule.forward,
                    ip=rule.ip,
                    port=rule.port,
                    status=rule.status,
                    body=rule.body,
                    note=rule.note,
                    group=name,
                )
            )
        groups.append({"name": name, "items": items})
    return groups


class DomainSet:
    """一次运行期间使用的只读视图：快速匹配域名 → DomainItem。"""

    def __init__(self, items: list[DomainItem]):
        self._exact: dict[str, DomainItem] = {}
        self._patterns: list[tuple[str, DomainItem]] = []
        for it in items:
            if not it.enabled or not it.match:
                continue
            if it.match.startswith("*."):
                self._patterns.append((it.match, it))
            else:
                self._exact[it.match] = it
        self._patterns.sort(key=lambda pair: -len(pair[0]))

    def match(self, host: str) -> DomainItem | None:
        name = (host or "").strip().lower().rstrip(".")
        if not name:
            return None
        item = self._exact.get(name)
        if item is not None:
            return item
        for pat, it in self._patterns:
            if fnmatch.fnmatchcase(name, pat):
                return it
        return None

    def __contains__(self, host: str) -> bool:
        return self.match(host) is not None

    def hosts(self) -> list[str]:
        return list(self._exact.keys())

    def patterns(self) -> list[str]:
        return [p for p, _ in self._patterns]

    def items(self) -> list[DomainItem]:
        return list(self._exact.values()) + [it for _, it in self._patterns]


class Projects:
    """projects.json 的内存模型。"""

    def __init__(self, groups: list[dict] | None = None):
        self.groups: list[dict] = groups if groups is not None else default_groups()
        for g in self.groups:
            g["name"] = str(g.get("name") or "未分组")
            g["items"] = [i if isinstance(i, DomainItem) else DomainItem.from_dict(i, g["name"]) for i in g.get("items", [])]
            for it in g["items"]:
                it.group = g["name"]

    # ---------- 持久化 ----------
    @classmethod
    def load(cls, path=None) -> "Projects":
        path = path or config.PROJECTS_FILE
        try:
            if path.exists():
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("groups"), list):
                    groups = []
                    for g in raw["groups"]:
                        if not isinstance(g, dict):
                            continue
                        items = [DomainItem.from_dict(i, g.get("name", "")) for i in g.get("items", []) if isinstance(i, dict)]
                        if items:
                            groups.append({"name": str(g.get("name") or "未分组"), "items": items})
                    if groups:
                        return cls(groups)
        except (OSError, ValueError):
            pass
        return cls(default_groups())

    def save(self, path=None) -> bool:
        path = path or config.PROJECTS_FILE
        data = {
            "version": config.PROJECTS_VERSION,
            "groups": [{"name": g["name"], "items": [it.to_dict() for it in g["items"]]} for g in self.groups],
        }
        try:
            config.HOME_DIR.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
            return True
        except OSError:
            return False

    # ---------- 查询 ----------
    def all_items(self) -> list[DomainItem]:
        return [it for g in self.groups for it in g["items"]]

    def enabled_items(self) -> list[DomainItem]:
        return [it for it in self.all_items() if it.enabled]

    def domain_set(self) -> DomainSet:
        return DomainSet(self.enabled_items())

    def hosts(self) -> list[str]:
        return [it.match for it in self.enabled_items() if not it.match.startswith("*.")]

    def patterns(self) -> list[str]:
        return [it.match for it in self.enabled_items() if it.match.startswith("*.")]

    def ports(self) -> tuple[int, ...]:
        out = {it.port for it in self.enabled_items() if it.port}
        return tuple(sorted(out))

    # ---------- 编辑 ----------
    def find(self, match: str) -> DomainItem | None:
        m = (match or "").strip().lower()
        for it in self.all_items():
            if it.match == m:
                return it
        return None

    def add_item(self, item: "DomainItem") -> bool:
        if not is_valid_host(item.match) or self.find(item.match):
            return False
        group = next((g for g in self.groups if g["name"] == item.group), None)
        if group is None:
            group = {"name": item.group or "自定义", "items": []}
            self.groups.append(group)
        item.group = group["name"]
        group["items"].append(item)
        return True

    def remove_item(self, match: str) -> bool:
        for g in self.groups:
            for idx, it in enumerate(g["items"]):
                if it.match == match:
                    del g["items"][idx]
                    return True
        return False

    def set_enabled(self, match: str, enabled: bool) -> bool:
        it = self.find(match)
        if it is None:
            return False
        it.enabled = bool(enabled)
        return True