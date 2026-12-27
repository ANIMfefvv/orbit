"""成就系统（纯数据驱动）：指标计数器 + 成就定义表 + 解锁记录。

- 指标（metrics）是累加计数器：加速时长、请求数、下载字节、启动次数、番茄数、桌宠互动等
- 每个成就 = 一个指标 + 目标值 goal；progress = min(1, metrics[metric] / goal)
- 解锁记录写入 orbit-data/achiev_state.json；解锁时触发 on_unlock 回调（界面弹提示）
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from . import config
from .store import read_json, write_json


@dataclass(frozen=True)
class Achievement:
    id: str
    name: str
    desc: str
    icon: str          # 徽章图案名（ui 层用它画徽章/映射素材）
    tier: str          # bronze | silver | gold | diamond
    metric: str
    goal: float
    unit: str = ""
    hidden: bool = False  # 隐藏成就：未解锁时不显示在成就页，完成后自动展出


# 成就表：id / 名称 / 描述 / 图案 / 等级 / 指标 / 目标
ACHIEVEMENTS: list[Achievement] = [
    # ── 入门 ──
    Achievement("first_start", "点火升空", "第一次启动轨道加速", "rocket", "bronze", "starts", 1, "次"),
    Achievement("first_request", "第一束光", "通过 Orbit 完成第 1 次请求", "spark", "bronze", "requests", 1, "次"),
    Achievement("first_mb", "越过大气层", "累计传输 1 MB 数据", "cloud", "bronze", "bytes", 1, "MB"),
    Achievement("first_pomodoro", "专注 25 分钟", "完成第一个番茄钟", "tomato", "bronze", "pomodoro", 1, "个"),
    Achievement("first_alarm", "守时星人", "创建第一个闹钟", "alarm", "bronze", "alarm_created", 1, "个"),
    Achievement("first_custom_line", "自建航线", "添加一条自定义线路", "route", "bronze", "custom_lines", 1, "条"),
    # ── 加速时长（分钟） ──
    Achievement("time_10m", "轨道巡航", "累计加速 10 分钟", "clock", "bronze", "seconds", 600, "分钟"),
    Achievement("time_1h", "星际漫游", "累计加速 1 小时", "planet", "silver", "seconds", 3600, "小时"),
    Achievement("time_10h", "深空领航", "累计加速 10 小时", "comet", "gold", "seconds", 36000, "小时"),
    Achievement("time_100h", "轨道常客", "累计加速 100 小时", "galaxy", "diamond", "seconds", 360000, "小时"),
    # ── 请求数 ──
    Achievement("req_100", "百次穿梭", "累计 100 次请求", "spark", "bronze", "requests", 100, "次"),
    Achievement("req_1000", "千次跃迁", "累计 1,000 次请求", "bolt", "silver", "requests", 1000, "次"),
    Achievement("req_10000", "万次星流", "累计 10,000 次请求", "galaxy", "gold", "requests", 10000, "次"),
    # ── 流量 ──
    Achievement("bytes_100m", "百兆星云", "累计传输 100 MB 数据", "cloud", "silver", "bytes", 100, "MB"),
    Achievement("bytes_1g", "吉咖星环", "累计传输 1 GB 数据", "ring", "gold", "bytes", 1024, "MB"),
    Achievement("bytes_10g", "数据银河", "累计传输 10 GB 数据", "galaxy", "diamond", "bytes", 10240, "MB"),
    # ── 启动次数 ──
    Achievement("starts_10", "十次点火", "累计启动加速 10 次", "rocket", "bronze", "starts", 10, "次"),
    Achievement("starts_50", "发射专家", "累计启动加速 50 次", "rocket", "silver", "starts", 50, "次"),
    Achievement("starts_100", "轨道站长", "累计启动加速 100 次", "rocket", "gold", "starts", 100, "次"),
    # ── 番茄钟 ──
    Achievement("pomodoro_5", "专注新星", "完成 5 个番茄钟", "tomato", "silver", "pomodoro", 5, "个"),
    Achievement("pomodoro_25", "心流大师", "完成 25 个番茄钟", "tomato", "gold", "pomodoro", 25, "个"),
    Achievement("pomodoro_100", "时间领主", "完成 100 个番茄钟", "hourglass", "diamond", "pomodoro", 100, "个"),
    # ── 秒表 / 计时 ──
    Achievement("stopwatch_10", "精准计时", "秒表计次 10 次", "timer", "bronze", "laps", 10, "次"),
    Achievement("countdown_done", "倒计时达人", "完成第一次倒计时", "hourglass", "bronze", "countdown_done", 1, "次"),
    Achievement("alarm_5", "闹钟收藏家", "创建 5 个闹钟", "alarm", "silver", "alarm_created", 5, "个"),
    # ── 桌宠 ──
    Achievement("pet_hello", "你好，星灵", "第一次和星灵小机器人互动", "pet", "bronze", "pet_clicks", 1, "次"),
    Achievement("pet_50", "星灵挚友", "和星灵互动 50 次", "pet", "silver", "pet_clicks", 50, "次"),
    Achievement("pet_200", "形影不离", "和星灵互动 200 次", "pet", "gold", "pet_clicks", 200, "次"),
    # ── 线路 ──
    Achievement("lines_10", "路网观察员", "测速 10 条线路", "route", "bronze", "lines_tested", 10, "条"),
    Achievement("lines_100", "线路大师", "测速 100 条线路", "route", "silver", "lines_tested", 100, "条"),
    Achievement("custom_3", "航线规划师", "添加 3 条自定义线路", "compass", "silver", "custom_lines", 3, "条"),
    # ── 夜猫子 ──
    Achievement("night_owl", "夜航者", "在凌晨 0~5 点使用过加速", "moon", "silver", "night_owl", 1, "次"),
    # ── 隐藏成就（未解锁时不显示，达成后自动现身） ──
    Achievement("hidden_early", "晨光信使", "在清晨 5~7 点启动加速", "sun", "bronze", "early_bird", 1, "次", hidden=True),
    Achievement("hidden_fast", "追光者", "用一条延迟达标的线路完成加速", "bolt", "silver", "fast_line", 1, "次", hidden=True),
    Achievement("hidden_pet10", "星灵的悄悄话", "和星灵小机器人互动 10 次", "pet", "bronze", "pet_clicks", 10, "次", hidden=True),
    Achievement("hidden_pomodoro10", "心无旁骛", "累计完成 10 个番茄钟", "tomato", "silver", "pomodoro", 10, "个", hidden=True),
    Achievement("hidden_night_pomo", "月下专注", "在凌晨 0~5 点完成一个番茄钟", "moon", "silver", "pomodoro_night", 1, "次", hidden=True),
    Achievement("hidden_countdown1h", "一小时守望", "设置一次 1 小时及以上的倒计时", "hourglass", "bronze", "countdown_long", 1, "次", hidden=True),
]

BY_ID: dict[str, Achievement] = {a.id: a for a in ACHIEVEMENTS}
TIER_LABEL = {"bronze": "青铜", "silver": "白银", "gold": "黄金", "diamond": "钻石"}
TIER_ORDER = {"bronze": 0, "silver": 1, "gold": 2, "diamond": 3}

# 换算成“MB”便于比较的字节指标名称
BYTE_METRIC = "bytes"


class AchievementManager:
    def __init__(self):
        self._lock = threading.RLock()
        self.metrics: dict[str, float] = {}
        self.unlocked: dict[str, float] = {}
        self.on_unlock = None  # callable(Achievement)
        self._dirty = False
        self._last_save = 0.0
        self._load()

    # ── 持久化 ──
    def _load(self) -> None:
        raw = read_json(config.ACHIEVEMENTS_FILE, {})
        if isinstance(raw, dict):
            m = raw.get("metrics") or {}
            u = raw.get("unlocked") or {}
            if isinstance(m, dict):
                self.metrics = {str(k): float(v) for k, v in m.items() if isinstance(v, (int, float))}
            if isinstance(u, dict):
                self.unlocked = {str(k): float(v) for k, v in u.items() if k in BY_ID}

    def save(self, force: bool = False) -> None:
        now = time.time()
        with self._lock:
            if not self._dirty:
                return
            if not force and now - self._last_save < 3.0:
                return
            data = {"version": 1, "metrics": self.metrics, "unlocked": self.unlocked}
            self._dirty = False
            self._last_save = now
        write_json(config.ACHIEVEMENTS_FILE, data)

    # ── 指标 ──
    def value(self, metric: str) -> float:
        with self._lock:
            return float(self.metrics.get(metric, 0.0))

    def set_max(self, metric: str, val: float) -> None:
        """把指标抬到 val（只增不减，用于和引擎累计用量同步）。"""
        if val <= 0:
            return
        with self._lock:
            if val > self.metrics.get(metric, 0.0) + 1e-9:
                self.metrics[metric] = float(val)
                self._dirty = True
                self._check_unlock()

    def bump(self, metric: str, amount: float = 1.0) -> None:
        if amount == 0:
            return
        with self._lock:
            self.metrics[metric] = float(self.metrics.get(metric, 0.0)) + float(amount)
            self._dirty = True
            self._check_unlock()

    def add_bytes(self, nbytes: float) -> None:
        if nbytes <= 0:
            return
        with self._lock:
            self.metrics[BYTE_METRIC] = float(self.metrics.get(BYTE_METRIC, 0.0)) + float(nbytes) / (1024.0 * 1024.0)
            self._dirty = True
            self._check_unlock()

    def set_bytes_total(self, nbytes: float) -> None:
        if nbytes <= 0:
            return
        mb = float(nbytes) / (1024.0 * 1024.0)
        with self._lock:
            if mb > self.metrics.get(BYTE_METRIC, 0.0) + 1e-6:
                self.metrics[BYTE_METRIC] = mb
                self._dirty = True
                self._check_unlock()

    def _progress_of(self, a: Achievement) -> tuple[float, float]:
        cur = float(self.metrics.get(a.metric, 0.0))
        goal = max(1e-9, float(a.goal))
        return cur, max(0.0, min(1.0, cur / goal))

    def _check_unlock(self) -> list[Achievement]:
        newly: list[Achievement] = []
        for a in ACHIEVEMENTS:
            if a.id in self.unlocked:
                continue
            cur, p = self._progress_of(a)
            if p >= 1.0 - 1e-12:
                self.unlocked[a.id] = time.time()
                newly.append(a)
        if newly:
            self._dirty = True
        if newly and callable(self.on_unlock):
            cb = self.on_unlock
            for a in newly:
                try:
                    cb(a)
                except Exception:
                    pass
        return newly

    # ── 对外：状态 ──
    def state(self) -> dict:
        with self._lock:
            items = []
            done = 0
            for a in ACHIEVEMENTS:
                cur, p = self._progress_of(a)
                unlocked = a.id in self.unlocked
                if unlocked:
                    done += 1
                # 隐藏成就：未解锁时不下发（页面不显示）；解锁后自动出现在列表里
                if a.hidden and not unlocked:
                    continue
                items.append(
                    {
                        "id": a.id,
                        "name": a.name,
                        "desc": a.desc,
                        "icon": a.icon,
                        "tier": a.tier,
                        "tier_label": TIER_LABEL.get(a.tier, a.tier),
                        "metric": a.metric,
                        "goal": a.goal,
                        "unit": a.unit,
                        "hidden": bool(a.hidden),
                        "current": round(cur, 2),
                        "progress": round(1.0 if unlocked else p, 4),
                        "unlocked": unlocked,
                        "unlocked_at": self.unlocked.get(a.id),
                    }
                )
            return {"available": True, "unlocked": done, "total": len(ACHIEVEMENTS), "items": items}

    def recent_unlocked(self, n: int = 3) -> list[dict]:
        st = self.state()["items"]
        got = [i for i in st if i["unlocked"]]
        got.sort(key=lambda i: i["unlocked_at"] or 0, reverse=True)
        return got[:n]