from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from threading import Lock

ITEM_STATUSES = ("queued", "processing", "succeeded", "failed", "canceled")
JOB_STATUSES = ("queued", "running", "succeeded", "partial", "failed", "canceled")
HTTP_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


def _escape_label(value: object) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def _format_number(value: float) -> str:
    if math.isinf(value):
        return "+Inf"
    return f"{value:.6g}"


_BUCKET_ORDER = {
    **{_format_number(bucket): index for index, bucket in enumerate(HTTP_DURATION_BUCKETS)},
    "+Inf": len(HTTP_DURATION_BUCKETS),
}


class RequestMetrics:
    """Small in-process Prometheus text collector with bounded label cardinality."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._requests: Counter[tuple[str, str, int]] = Counter()
        self._duration_buckets: Counter[tuple[str, str, str]] = Counter()
        self._duration_sums: Counter[tuple[str, str]] = Counter()
        self._duration_counts: Counter[tuple[str, str]] = Counter()

    def observe_request(
        self,
        method: str,
        route: str,
        status: int,
        duration_seconds: float,
    ) -> None:
        safe_duration = max(0.0, duration_seconds)
        key = (method.upper(), route)
        with self._lock:
            self._requests[(method.upper(), route, int(status))] += 1
            for bucket in HTTP_DURATION_BUCKETS:
                if safe_duration <= bucket:
                    self._duration_buckets[(*key, _format_number(bucket))] += 1
            self._duration_buckets[(*key, "+Inf")] += 1
            self._duration_sums[key] += safe_duration
            self._duration_counts[key] += 1

    def render(
        self,
        snapshot: Mapping[str, object] | None,
        *,
        database_ok: bool,
    ) -> str:
        lines = [
            "# HELP textlab_http_requests_total Total HTTP requests handled.",
            "# TYPE textlab_http_requests_total counter",
        ]
        with self._lock:
            request_items = sorted(self._requests.items())
            bucket_items = sorted(
                self._duration_buckets.items(),
                key=lambda item: (item[0][0], item[0][1], _BUCKET_ORDER[item[0][2]]),
            )
            sum_items = sorted(self._duration_sums.items())
            count_items = sorted(self._duration_counts.items())

        for (method, route, status), count in request_items:
            labels = (
                f'method="{_escape_label(method)}",'
                f'route="{_escape_label(route)}",'
                f'status="{status}"'
            )
            lines.append(f"textlab_http_requests_total{{{labels}}} {count}")

        lines.extend(
            [
                "# HELP textlab_http_request_duration_seconds HTTP request latency.",
                "# TYPE textlab_http_request_duration_seconds histogram",
            ]
        )
        for (method, route, le), count in bucket_items:
            labels = (
                f'method="{_escape_label(method)}",'
                f'route="{_escape_label(route)}",'
                f'le="{le}"'
            )
            lines.append(
                f"textlab_http_request_duration_seconds_bucket{{{labels}}} {count}"
            )
        for (method, route), total in sum_items:
            labels = (
                f'method="{_escape_label(method)}",'
                f'route="{_escape_label(route)}"'
            )
            lines.append(
                f"textlab_http_request_duration_seconds_sum{{{labels}}} {total:.9f}"
            )
        for (method, route), count in count_items:
            labels = (
                f'method="{_escape_label(method)}",'
                f'route="{_escape_label(route)}"'
            )
            lines.append(
                f"textlab_http_request_duration_seconds_count{{{labels}}} {count}"
            )

        items = snapshot.get("items", {}) if snapshot else {}
        jobs = snapshot.get("jobs", {}) if snapshot else {}
        lines.extend(
            [
                "# HELP textlab_database_up Whether the metrics database query succeeded.",
                "# TYPE textlab_database_up gauge",
                f"textlab_database_up {1 if database_ok else 0}",
                "# HELP textlab_queue_items Current analysis items by state.",
                "# TYPE textlab_queue_items gauge",
            ]
        )
        for status in ITEM_STATUSES:
            lines.append(
                f'textlab_queue_items{{status="{status}"}} '
                f"{int(items.get(status, 0)) if isinstance(items, Mapping) else 0}"
            )
        lines.extend(
            [
                "# HELP textlab_queue_jobs Current analysis jobs by state.",
                "# TYPE textlab_queue_jobs gauge",
            ]
        )
        for status in JOB_STATUSES:
            lines.append(
                f'textlab_queue_jobs{{status="{status}"}} '
                f"{int(jobs.get(status, 0)) if isinstance(jobs, Mapping) else 0}"
            )

        active_model = snapshot.get("active_model") if snapshot else None
        lines.extend(
            [
                "# HELP textlab_active_model_info Currently active model metadata.",
                "# TYPE textlab_active_model_info gauge",
            ]
        )
        if isinstance(active_model, Mapping):
            labels = (
                f'version="{_escape_label(active_model.get("version", ""))}",'
                f'backend="{_escape_label(active_model.get("backend", ""))}"'
            )
            lines.append(f"textlab_active_model_info{{{labels}}} 1")
        lines.append("")
        return "\n".join(lines)
