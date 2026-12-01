"""轻量进程内指标注册表（Prometheus 文本格式）。

多 worker 部署时由 Prometheus 分别抓取各进程；不将指标写入数据库，避免热点写。
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict

_LOCK = threading.Lock()
_COUNTERS: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
_GAUGES: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
_HISTOGRAMS: dict[tuple[str, tuple[tuple[str, str], ...]], dict] = {}
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _key(name: str, labels: dict | None) -> tuple[str, tuple[tuple[str, str], ...]]:
    return name, tuple(sorted((str(k), str(v)) for k, v in (labels or {}).items()))


def inc(name: str, labels: dict | None = None, amount: float = 1.0) -> None:
    with _LOCK:
        _COUNTERS[_key(name, labels)] += amount


def gauge(name: str, value: float, labels: dict | None = None) -> None:
    with _LOCK:
        _GAUGES[_key(name, labels)] = value


def observe(name: str, value: float, labels: dict | None = None) -> None:
    key = _key(name, labels)
    with _LOCK:
        item = _HISTOGRAMS.setdefault(key, {
            "count": 0, "sum": 0.0,
            "buckets": {bucket: 0 for bucket in _BUCKETS},
        })
        item["count"] += 1
        item["sum"] += value
        for bucket in _BUCKETS:
            if value <= bucket:
                item["buckets"][bucket] += 1


def _labels_text(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    return "{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}"


def render() -> str:
    lines: list[str] = []
    with _LOCK:
        for (name, labels), value in sorted(_COUNTERS.items()):
            lines.append(f"# TYPE {name} counter")
            lines.append(f"{name}{_labels_text(labels)} {value:g}")
        for (name, labels), value in sorted(_GAUGES.items()):
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{name}{_labels_text(labels)} {value:g}")
        for (name, labels), item in sorted(_HISTOGRAMS.items()):
            lines.append(f"# TYPE {name} histogram")
            cumulative = 0
            for bucket in _BUCKETS:
                cumulative = item["buckets"][bucket]
                lines.append(
                    f'{name}_bucket{_labels_text(labels + (("le", str(bucket)),))} {cumulative}')
            lines.append(f'{name}_bucket{_labels_text(labels + (("le", "+Inf"),))} {item["count"]}')
            lines.append(f"{name}_sum{_labels_text(labels)} {item['sum']:g}")
            lines.append(f"{name}_count{_labels_text(labels)} {item['count']}")
    return "\n".join(lines) + "\n"


def snapshot() -> dict:
    with _LOCK:
        return {
            "counters": {f"{name}{_labels_text(labels)}": value
                         for (name, labels), value in _COUNTERS.items()},
            "gauges": {f"{name}{_labels_text(labels)}": value
                       for (name, labels), value in _GAUGES.items()},
            "histograms": {f"{name}{_labels_text(labels)}": {
                "count": item["count"], "sum": item["sum"]}
                for (name, labels), item in _HISTOGRAMS.items()},
        }


class Timer:
    def __init__(self, name: str, labels: dict | None = None):
        self.name, self.labels = name, labels

    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        observe(self.name, time.perf_counter() - self.start, self.labels)
        return False
