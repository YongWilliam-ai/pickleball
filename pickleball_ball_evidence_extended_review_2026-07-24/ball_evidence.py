"""High-confidence, text-safe evidence derived from Pickleball ball tracking.

This module deliberately treats the tracking output as timing evidence, not as
calibrated court geometry. Raw X/Y values and ``distance_to_line`` are never
used to infer court zones, player identity, shot type, or landing location.
"""

from __future__ import annotations

from collections import Counter
from typing import Any


DEFAULT_MATCH_TOLERANCE_SEC = 0.15


def _as_float(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _event_range(event: dict[str, Any]) -> tuple[float | None, float | None]:
    return (
        _as_float(event.get("event_start_timestamp", event.get("start_timestamp"))),
        _as_float(event.get("event_end_timestamp", event.get("end_timestamp"))),
    )


def _prediction_range(prediction: dict[str, Any]) -> tuple[float | None, float | None]:
    return _as_float(prediction.get("start")), _as_float(prediction.get("end"))


def _segment_index(row: dict[str, Any]) -> int | None:
    value = row.get("segment_index", row.get("folder_idx"))
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _base_evidence(event_id: Any) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "status": "unmatched",
        "provenance": {"source": "ball_tracking"},
        "tracking_quality": "unavailable",
        "metrics": {},
        "confirmed_fact_ids": [],
        "confirmed_facts_zh": [],
        "rejected_inferences": [
            "court_zone_unavailable_without_profile",
            "player_identity_unavailable_from_ball_tracking",
            "shot_type_unavailable_from_ball_tracking",
            "distance_to_line_not_a_court_zone_metric",
        ],
    }


def _frame_offsets(points: list[dict[str, Any]], fps: float, duration: float) -> list[float]:
    offsets: list[float] = []
    for point in points:
        frame = _as_float(point.get("frame"))
        if frame is None or frame < 0 or fps <= 0:
            continue
        offsets.append(round(min(max(frame / fps, 0.0), duration), 3))
    return sorted(set(offsets))


def _quality(visible_ratio: float, signal_count: int) -> str:
    if visible_ratio >= 0.5 and signal_count >= 3:
        return "high"
    if visible_ratio >= 0.25 and signal_count >= 2:
        return "medium"
    return "low"


def _safe_commentary_facts(metrics: dict[str, Any], quality: str) -> tuple[list[str], list[str]]:
    """Return only non-geometric rhythm facts suitable for a language prompt."""
    if quality != "high":
        return [], []

    hit_count = int(metrics["hit_count"])
    crossing_count = int(metrics["crossing_count"])
    fact_ids: list[str] = []
    facts_zh: list[str] = []
    if hit_count <= 2 or crossing_count <= 1:
        fact_ids.append("brief_rally")
        facts_zh.append("球軌跡證據：回合屬短促來回。")
    elif hit_count >= 5 and crossing_count >= 4:
        fact_ids.append("sustained_rally")
        facts_zh.append("球軌跡證據：回合有連續來回。")
    return fact_ids, facts_zh


def _build_metrics(raw: dict[str, Any], prediction: dict[str, Any]) -> dict[str, Any]:
    fps = _as_float(raw.get("fps"), 60.0) or 60.0
    start, end = _prediction_range(prediction)
    duration = max((end or 0.0) - (start or 0.0), 0.0)
    if duration <= 0:
        duration = _as_float((raw.get("folder_time_info") or {}).get("duration"), 0.0) or 0.0

    hit_points = [item for item in list(raw.get("hit_points") or []) if isinstance(item, dict)]
    bounce_points = [item for item in list(raw.get("bounce_points") or []) if isinstance(item, dict)]
    crossings = [item for item in list(raw.get("crossings") or []) if isinstance(item, dict)]
    all_offsets = [
        *_frame_offsets(hit_points, fps, duration),
        *_frame_offsets(bounce_points, fps, duration),
        *_frame_offsets(crossings, fps, duration),
    ]

    vis_info = dict(raw.get("vis_time_info") or {})
    total_frames = _as_float(raw.get("total_frames"), _as_float(prediction.get("total_frames"), 0.0)) or 0.0
    visible_frames = _as_float(vis_info.get("vis_frame_count"), _as_float(prediction.get("visible_frames"), 0.0)) or 0.0
    visible_ratio = round(visible_frames / total_frames, 3) if total_frames > 0 else 0.0

    return {
        "hit_count": len(hit_points),
        "bounce_count": len(bounce_points),
        "crossing_count": len(crossings),
        "visible_ratio": visible_ratio,
        "visible_start_sec": _as_float(vis_info.get("vis_start_clip_sec")),
        "visible_end_sec": _as_float(vis_info.get("vis_end_clip_sec")),
        "last_live_offset_sec": round(max(all_offsets), 3) if all_offsets else None,
    }


def build_ball_evidence(
    events: list[dict[str, Any]],
    prediction_summary: list[dict[str, Any]],
    all_ball_analysis: list[dict[str, Any]],
    *,
    match_tolerance_sec: float = DEFAULT_MATCH_TOLERANCE_SEC,
) -> dict[Any, dict[str, Any]]:
    """Build text-safe tracking evidence keyed by event ID.

    A segment is usable only when exactly one prediction matches one event by
    both endpoint timestamps and the matching segment is not claimed by another
    event. Unmatched, ambiguous, or lower-quality cases never receive prompt
    facts, so callers can safely fall back to their existing event metadata.
    """
    analysis_by_segment = {
        index: row
        for row in all_ball_analysis
        if isinstance(row, dict)
        for index in [_segment_index(row)]
        if index is not None
    }
    valid_predictions = [row for row in prediction_summary if isinstance(row, dict) and _segment_index(row) is not None]
    candidates_by_event: dict[Any, list[tuple[dict[str, Any], float, float]]] = {}

    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = event.get("event_id")
        event_start, event_end = _event_range(event)
        candidates: list[tuple[dict[str, Any], float, float]] = []
        if event_start is not None and event_end is not None:
            for prediction in valid_predictions:
                prediction_start, prediction_end = _prediction_range(prediction)
                if prediction_start is None or prediction_end is None:
                    continue
                start_delta = abs(prediction_start - event_start)
                end_delta = abs(prediction_end - event_end)
                if start_delta <= match_tolerance_sec and end_delta <= match_tolerance_sec:
                    candidates.append((prediction, round(start_delta, 3), round(end_delta, 3)))
        candidates_by_event[event_id] = candidates

    segment_claims = Counter(
        _segment_index(candidates[0][0])
        for candidates in candidates_by_event.values()
        if len(candidates) == 1
    )
    result: dict[Any, dict[str, Any]] = {}

    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = event.get("event_id")
        evidence = _base_evidence(event_id)
        candidates = candidates_by_event.get(event_id, [])
        if len(candidates) != 1:
            if len(candidates) > 1:
                evidence["status"] = "ambiguous"
                evidence["rejected_inferences"].append("multiple_time_matches")
            else:
                evidence["rejected_inferences"].append("no_unique_time_match")
            result[event_id] = evidence
            continue

        prediction, start_delta, end_delta = candidates[0]
        segment_index = _segment_index(prediction)
        if segment_claims[segment_index] > 1:
            evidence["status"] = "ambiguous"
            evidence["rejected_inferences"].append("segment_claimed_by_multiple_events")
            result[event_id] = evidence
            continue

        raw = analysis_by_segment.get(segment_index)
        if raw is None:
            evidence["status"] = "matched_without_analysis"
            evidence["provenance"].update(
                {
                    "segment_index": segment_index,
                    "match_delta_start_sec": start_delta,
                    "match_delta_end_sec": end_delta,
                    "match_max_delta_sec": max(start_delta, end_delta),
                }
            )
            evidence["rejected_inferences"].append("analysis_segment_missing")
            result[event_id] = evidence
            continue

        metrics = _build_metrics(raw, prediction)
        signal_count = metrics["hit_count"] + metrics["bounce_count"] + metrics["crossing_count"]
        quality = _quality(float(metrics["visible_ratio"]), signal_count)
        evidence["provenance"].update(
            {
                "segment_index": segment_index,
                "match_delta_start_sec": start_delta,
                "match_delta_end_sec": end_delta,
                "match_max_delta_sec": max(start_delta, end_delta),
            }
        )
        evidence["metrics"] = metrics
        evidence["tracking_quality"] = quality
        if quality != "high":
            evidence["status"] = "matched_low_quality"
            evidence["rejected_inferences"].append("tracking_quality_below_prompt_threshold")
            result[event_id] = evidence
            continue

        fact_ids, facts_zh = _safe_commentary_facts(metrics, quality)
        evidence["status"] = "matched_high_confidence"
        evidence["confirmed_fact_ids"] = fact_ids
        evidence["confirmed_facts_zh"] = facts_zh
        result[event_id] = evidence

    return result
