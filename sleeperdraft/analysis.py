import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple
from zoneinfo import ZoneInfo

import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch

from .constants import DRAFT_ORDER

EST = ZoneInfo("America/New_York")
FONT_FAMILIES = ["Poppins"]

# Optional local Poppins font properties (populated if available)
POPPINS_REG_PROP = None
POPPINS_SEMI_PROP = None
POPPINS_MED_PROP = None
POPPINS_LIGHT_PROP = None


def _to_et_iso(epoch_ms: int) -> str:
    dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).astimezone(EST)
    return dt.isoformat()


def _format_duration_ms(ms: int) -> str:
    if ms < 0:
        ms = 0
    td = timedelta(milliseconds=ms)
    total_seconds = int(td.total_seconds())
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    milliseconds = ms % 1000
    return f"{hours}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def _resolve_drafter(round_no: int, round_pick_no: int) -> str:
    num_teams = len(DRAFT_ORDER)
    if round_no % 2 == 1:
        return DRAFT_ORDER.get(round_pick_no, "unknown")
    reversed_idx = num_teams + 1 - round_pick_no
    return DRAFT_ORDER.get(reversed_idx, "unknown")


def _partition_messages(
    messages: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    picks: List[Dict[str, Any]] = []
    pauses_resumes: List[Dict[str, Any]] = []

    for m in messages:
        att = m.get("attachment", {})
        t = att.get("type")
        if t == "draft_pick":
            picks.append(m)
        elif t in {"draft_pause", "draft_resume"}:
            pauses_resumes.append(m)

    picks.sort(key=lambda m: m.get("created", 0))
    pauses_resumes.sort(key=lambda m: m.get("created", 0))
    return picks, pauses_resumes


def analyze_draft_times(
    input_path: str, initial_prev_created_ms: int = 1756083640495
) -> Dict[str, Any]:
    with open(input_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    messages: List[Dict[str, Any]] = data.get("messages", [])
    picks, pauses_resumes = _partition_messages(messages)

    per_pick: List[Dict[str, Any]] = []
    per_user_accum: Dict[str, Dict[str, Any]] = {}

    def events_between(start_ms: int, end_ms: int) -> List[Dict[str, Any]]:
        result_events: List[Dict[str, Any]] = []
        for e in pauses_resumes:
            created = e.get("created", 0)
            if start_ms < created <= end_ms:
                result_events.append(
                    {
                        "type": e.get("attachment", {}).get("type"),
                        "created_epoch_ms": created,
                        "created_et": _to_et_iso(created),
                    }
                )
        return result_events

    prev_created = initial_prev_created_ms
    draft_start_ms = picks[0].get("created", prev_created) if picks else prev_created
    for pick in picks:
        created = pick.get("created", 0)
        att_data = pick.get("attachment", {}).get("data", {})
        pd = att_data.get("pick_data", {})
        round_no = int(pd.get("round", 0) or 0)
        round_pick_no = int(pd.get("round_pick_no", 0) or 0)
        pick_no = int(pd.get("pick_no", 0) or 0)

        drafter = _resolve_drafter(round_no, round_pick_no)
        delta_ms = max(0, int(created) - int(prev_created))

        pr_events = events_between(prev_created, created)

        # Extract minimal player details for downstream visuals
        player_data = pd.get("player", {}) if isinstance(pd, dict) else {}
        per_pick.append(
            {
                "pick_no": pick_no,
                "round": round_no,
                "round_pick_no": round_pick_no,
                "drafter": drafter,
                "created_epoch_ms": created,
                "created_et": _to_et_iso(created),
                "time_to_draft_ms": delta_ms,
                "time_to_draft_hms": _format_duration_ms(delta_ms),
                "pause_resume_events": pr_events,
                "message_id": pick.get("message_id"),
                "player": {
                    "first_name": player_data.get("first_name"),
                    "last_name": player_data.get("last_name"),
                    "position": player_data.get("position"),
                    "team": player_data.get("team"),
                },
            }
        )

        u = per_user_accum.setdefault(
            drafter,
            {"total_time_ms": 0, "pick_count": 0, "picks": []},
        )
        u["total_time_ms"] += delta_ms
        u["pick_count"] += 1
        u["picks"].append(pick_no)

        prev_created = created

    for user, rec in per_user_accum.items():
        pc = max(1, rec["pick_count"])
        rec["avg_time_ms"] = int(rec["total_time_ms"] / pc)
        rec["avg_time_hms"] = _format_duration_ms(rec["avg_time_ms"])
        rec["total_time_hms"] = _format_duration_ms(rec["total_time_ms"])

    draft_end_ms = picks[-1].get("created", draft_start_ms) if picks else draft_start_ms

    result: Dict[str, Any] = {
        "summary": {
            "num_picks": len(picks),
            "total_drafters": len(DRAFT_ORDER),
            "draft_start_et": _to_et_iso(draft_start_ms),
            "draft_end_et": _to_et_iso(draft_end_ms),
        },
        "per_user": per_user_accum,
        "picks": per_pick,
    }

    return result


def _is_off_hours_et(epoch_ms: int) -> bool:
    dt_et = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).astimezone(EST)
    hour = dt_et.hour
    return hour >= 23 or hour < 10


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _minutes(ms: int) -> float:
    return ms / 1000.0 / 60.0


def _hours(ms: int) -> float:
    return _minutes(ms) / 60.0


def _px(px: int) -> float:
    # Convert CSS-like px to points for matplotlib (approx, 96 dpi baseline)
    return px * 72.0 / 96.0


def _try_register_local_poppins() -> None:
    try:
        # Look for Poppins ttf in project under Poppins directory
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates = [
            os.path.join(root, "Poppins", "Poppins-Regular.ttf"),
            os.path.join(root, "Poppins", "Poppins-Light.ttf"),
            os.path.join(root, "Poppins", "Poppins-Medium.ttf"),
            os.path.join(root, "Poppins", "Poppins-SemiBold.ttf"),
        ]
        added = False
        for path in candidates:
            if os.path.exists(path):
                try:
                    fm.fontManager.addfont(path)
                    added = True
                except Exception:
                    pass
        if added:
            try:
                fm._rebuild()
            except Exception:
                pass
    except Exception:
        pass


def _plot_avg_total_by_user(per_user: Dict[str, Dict[str, Any]], out_dir: str) -> str:
    if not per_user:
        return ""
    users = sorted(per_user.keys())
    avg_minutes = [_minutes(per_user[u]["avg_time_ms"]) for u in users]
    total_hours = [_hours(per_user[u]["total_time_ms"]) for u in users]

    fig, ax1 = plt.subplots(figsize=(14, 7))
    x = list(range(len(users)))

    width = 0.4
    ax1.bar(
        [i - width / 2 for i in x],
        avg_minutes,
        width=width,
        label="Avg minutes per pick",
    )
    ax2 = ax1.twinx()
    ax2.bar(
        [i + width / 2 for i in x],
        total_hours,
        width=width,
        color="#ff7f0e",
        label="Total hours",
    )

    ax1.set_xticks(x)
    ax1.set_xticklabels(users, rotation=45, ha="right")
    ax1.set_ylabel("Avg minutes per pick")
    ax2.set_ylabel("Total hours")
    ax1.set_title("Average time and total time by user")

    handles_labels = []
    for ax in [ax1, ax2]:
        h, labels = ax.get_legend_handles_labels()
        handles_labels.extend(list(zip(h, labels)))
    uniq = []
    seen = set()
    for h, labels in handles_labels:
        if labels not in seen:
            uniq.append((h, labels))
            seen.add(labels)
    if uniq:
        ax1.legend(*zip(*uniq), loc="upper right")

    _ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "avg_total_by_user.png")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_avg_total_by_user_filtered(
    per_user: Dict[str, Dict[str, Any]], picks: List[Dict[str, Any]], out_dir: str
) -> str:
    # Build filtered per-user totals excluding off-hours (11pm–10am ET)
    user_totals: Dict[str, Dict[str, int]] = {}
    for user in per_user.keys():
        user_totals[user] = {"total_ms": 0, "count": 0}

    for p in picks:
        created_ms = int(p.get("created_epoch_ms") or p.get("created", 0))
        if _is_off_hours_et(created_ms):
            continue
        user = p.get("drafter", "unknown")
        if user not in user_totals:
            user_totals[user] = {"total_ms": 0, "count": 0}
        user_totals[user]["total_ms"] += int(p.get("time_to_draft_ms", 0))
        user_totals[user]["count"] += 1

    users = sorted(user_totals.keys())
    if not users:
        return ""

    avg_minutes = []
    total_hours = []
    for u in users:
        total_ms = user_totals[u]["total_ms"]
        cnt = max(1, user_totals[u]["count"])  # avoid div by zero
        avg_minutes.append(_minutes(int(total_ms / cnt)))
        total_hours.append(_hours(total_ms))

    fig, ax1 = plt.subplots(figsize=(14, 7))
    x = list(range(len(users)))

    width = 0.4
    ax1.bar(
        [i - width / 2 for i in x],
        avg_minutes,
        width=width,
        label="Avg minutes per pick (filtered)",
    )
    ax2 = ax1.twinx()
    ax2.bar(
        [i + width / 2 for i in x],
        total_hours,
        width=width,
        color="#ff7f0e",
        label="Total hours (filtered)",
    )

    ax1.set_xticks(x)
    ax1.set_xticklabels(users, rotation=45, ha="right")
    ax1.set_ylabel("Avg minutes per pick")
    ax2.set_ylabel("Total hours")
    ax1.set_title("Average time and total time by user (off-hours excluded)")

    handles_labels = []
    for ax in [ax1, ax2]:
        h, labels = ax.get_legend_handles_labels()
        handles_labels.extend(list(zip(h, labels)))
    uniq = []
    seen = set()
    for h, labels in handles_labels:
        if labels not in seen:
            uniq.append((h, labels))
            seen.add(labels)
    if uniq:
        ax1.legend(*zip(*uniq), loc="upper right")

    _ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "avg_total_by_user_filtered.png")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_pick_times_series(
    picks: List[Dict[str, Any]], pauses_resumes: List[Dict[str, Any]], out_dir: str
) -> str:
    if not picks:
        return ""

    # Chronological X/Y series
    x_points: List[datetime] = []
    y_points: List[float] = []
    drafters: List[str] = []
    start_times: List[datetime] = []  # start of the user's pick window

    for p in picks:
        created_ms = int(p.get("created_epoch_ms") or p.get("created", 0))
        delta_ms = int(p.get("time_to_draft_ms", 0))
        end_dt = datetime.fromtimestamp(created_ms / 1000, tz=EST)
        start_dt = datetime.fromtimestamp((created_ms - delta_ms) / 1000, tz=EST)
        minutes = _minutes(delta_ms)

        x_points.append(end_dt)
        y_points.append(minutes)
        drafters.append(p.get("drafter", "unknown"))
        start_times.append(start_dt)

    fig, ax = plt.subplots(figsize=(24, 7))

    # Shade pause->resume intervals first
    events_sorted = sorted(pauses_resumes, key=lambda e: int(e.get("created", 0)))
    current_pause_dt: datetime | None = None
    for e in events_sorted:
        t = e.get("attachment", {}).get("type")
        dt = datetime.fromtimestamp(int(e.get("created", 0)) / 1000, tz=EST)
        if t == "draft_pause":
            current_pause_dt = dt
        elif t == "draft_resume" and current_pause_dt is not None:
            ax.axvspan(current_pause_dt, dt, color="gray", alpha=0.15)
            current_pause_dt = None

    # Draw a single neutral polyline across all picks
    ax.plot(x_points, y_points, color="#C0C0C0", linewidth=1.0, zorder=1)

    # Color map by user for markers and per-pick left segment
    cmap = plt.get_cmap("tab20")
    users = sorted(set(drafters))
    user_color = {u: cmap(i % 20) for i, u in enumerate(users)}

    # For each pick, draw a colored segment that follows the neutral trend line
    # by connecting the previous point to this point using the user's color.
    for i in range(len(x_points)):
        color = user_color.get(drafters[i], "#1f77b4")
        if i > 0:
            ax.plot(
                [x_points[i - 1], x_points[i]],
                [y_points[i - 1], y_points[i]],
                color=color,
                linewidth=3.0,
                zorder=2,
            )
        # Marker at the pick point
        ax.plot(
            x_points[i], y_points[i], marker="o", color=color, markersize=5, zorder=3
        )

    # Vertical markers for pause/resume
    for e in events_sorted:
        dt = datetime.fromtimestamp(int(e.get("created", 0)) / 1000, tz=EST)
        t = e.get("attachment", {}).get("type")
        color = "red" if t == "draft_pause" else "green"
        ax.axvline(dt, color=color, alpha=0.5, linestyle="--", linewidth=1)

    ax.set_xlabel("Time (ET)")
    ax.set_ylabel("Minutes to draft")
    ax.set_title("Time to draft over time")

    # Legend for users
    handles = []
    labels = []
    for u, c in user_color.items():
        (h,) = ax.plot([], [], marker="o", color=c, linestyle="none")
        handles.append(h)
        if len(u) > 14:
            u = u[:12] + "..."
        labels.append(u)
    if handles:
        ax.legend(handles, labels, loc="best", ncol=1)

    # Mark round start/end with horizontal bracket-like lines at the top
    try:
        round_to_indices: Dict[int, Tuple[int, int]] = {}
        for idx, p in enumerate(picks):
            r = int(p.get("round", 0) or 0)
            if r not in round_to_indices:
                round_to_indices[r] = (idx, idx)
            else:
                start_i, _ = round_to_indices[r]
                round_to_indices[r] = (start_i, idx)

        if y_points:
            y_min, y_max = min(y_points), max(y_points)
        else:
            y_min, y_max = 0.0, 1.0
        bracket_y = y_max + max(0.4, (y_max - y_min) * 0.08)
        tick_h = max(0.2, (y_max - y_min) * 0.04)
        label_off = max(0.15, (y_max - y_min) * 0.03)

        for r in sorted(round_to_indices.keys()):
            start_i, end_i = round_to_indices[r]
            x_start = x_points[start_i]
            x_end = x_points[end_i]
            # Horizontal bracket
            ax.hlines(bracket_y, x_start, x_end, color="#666", linewidth=1.5)
            # Down ticks at ends
            ax.vlines(
                [x_start, x_end],
                [bracket_y - tick_h, bracket_y - tick_h],
                [bracket_y, bracket_y],
                color="#666",
                linewidth=1.5,
            )
            # Round label centered below the bracket
            x_mid = x_start + (x_end - x_start) / 2
            ax.text(
                x_mid,
                bracket_y - tick_h - label_off,
                f"R{r}",
                ha="center",
                va="top",
                fontsize=9,
                color="#555",
            )

        # Ensure the bracket area is visible
        ax.set_ylim(
            bottom=None,
            top=bracket_y + tick_h + label_off + max(0.2, (y_max - y_min) * 0.05),
        )
    except Exception:
        pass

    _ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "time_to_draft_series.png")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_ranking_filtered(
    per_user: Dict[str, Dict[str, Any]], picks: List[Dict[str, Any]], out_dir: str
) -> str:
    if not picks:
        return ""
    # Compute filtered averages excluding picks created between 11pm and 10am ET
    user_to_values: Dict[str, List[int]] = {u: [] for u in per_user.keys()}
    for p in picks:
        created_ms = int(p.get("created_epoch_ms") or p.get("created", 0))
        if _is_off_hours_et(created_ms):
            continue
        user = p.get("drafter", "unknown")
        user_to_values.setdefault(user, []).append(int(p.get("time_to_draft_ms", 0)))

    users: List[str] = []
    filtered_avg_minutes: List[float] = []
    for user, vals in user_to_values.items():
        if not vals:
            continue
        users.append(user)
        filtered_avg_minutes.append(_minutes(int(sum(vals) / len(vals))))

    if not users:
        return ""

    # Rank by average ascending (fastest first)
    order = sorted(range(len(users)), key=lambda i: filtered_avg_minutes[i])
    users = [users[i] for i in order]
    filtered_avg_minutes = [filtered_avg_minutes[i] for i in order]

    fig, ax = plt.subplots(figsize=(12, 8))
    ax.barh(users, filtered_avg_minutes, color="#1f77b4")
    ax.invert_yaxis()
    ax.set_xlabel("Filtered avg minutes per pick (10am-11pm ET)")
    ax.set_title("Fastest to slowest drafters (off-hours excluded)")

    _ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "ranking_filtered.png")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_ranking_unfiltered(per_user: Dict[str, Dict[str, Any]], out_dir: str) -> str:
    users: List[str] = []
    avg_minutes: List[float] = []
    for user, rec in per_user.items():
        if rec.get("pick_count", 0) <= 0:
            continue
        users.append(user)
        avg_minutes.append(_minutes(int(rec.get("avg_time_ms", 0))))

    if not users:
        return ""

    # Rank by average ascending (fastest first)
    order = sorted(range(len(users)), key=lambda i: avg_minutes[i])
    users = [users[i] for i in order]
    avg_minutes = [avg_minutes[i] for i in order]

    fig, ax = plt.subplots(figsize=(12, 8))
    ax.barh(users, avg_minutes, color="#1f77b4")
    ax.invert_yaxis()
    ax.set_xlabel("Avg minutes per pick (unfiltered)")
    ax.set_title("Fastest to slowest drafters (unfiltered)")

    _ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "ranking_unfiltered.png")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_user_timelines(
    picks: List[Dict[str, Any]],
    out_dir: str,
    draft_start_ms: int = 1756083640495,
    draft_end_ms: int = 1756764143722,
) -> None:
    if not picks:
        return

    # Prepare data by user: list of (start_dt, end_dt, round)
    user_to_segments: Dict[str, List[Tuple[datetime, datetime, int]]] = {}
    max_round = 0
    for p in picks:
        created = int(p.get("created_epoch_ms") or p.get("created", 0))
        delta = int(p.get("time_to_draft_ms", 0))
        end_dt = datetime.fromtimestamp(created / 1000, tz=EST)
        start_dt = datetime.fromtimestamp((created - delta) / 1000, tz=EST)
        r = int(p.get("round", 0) or 0)
        user = p.get("drafter", "unknown")
        max_round = max(max_round, r)
        user_to_segments.setdefault(user, []).append((start_dt, end_dt, r))

    # Normalize segments per user to chronological order
    for segs in user_to_segments.values():
        segs.sort(key=lambda t: t[0])

    # Compute shading intervals for off-hours per day
    start_dt = datetime.fromtimestamp(draft_start_ms / 1000, tz=EST)
    end_dt = datetime.fromtimestamp(draft_end_ms / 1000, tz=EST)

    def iter_offhour_spans() -> List[Tuple[datetime, datetime]]:
        spans: List[Tuple[datetime, datetime]] = []
        day = start_dt.date()
        last_day = end_dt.date()
        while day <= last_day:
            day_start = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=EST)
            morning_end = datetime(day.year, day.month, day.day, 10, 0, 0, tzinfo=EST)
            night_start = datetime(day.year, day.month, day.day, 23, 0, 0, tzinfo=EST)
            day_end = datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=EST)

            spans.append((max(day_start, start_dt), min(morning_end, end_dt)))
            spans.append((max(night_start, start_dt), min(day_end, end_dt)))
            day = day + timedelta(days=1)
        return [(a, b) for (a, b) in spans if a < b]

    offhour_spans = iter_offhour_spans()

    # Colors per user
    cmap = plt.get_cmap("tab20")
    users = sorted(user_to_segments.keys())
    user_color = {u: cmap(i % 20) for i, u in enumerate(users)}

    # Output directory
    target_dir = os.path.join(out_dir, "user_timelines")
    _ensure_dir(target_dir)

    # Create one chart per user
    for user in users:
        segs = user_to_segments.get(user, [])
        fig, ax = plt.subplots(figsize=(28, 6))

        # Shade off-hours background
        for a, b in offhour_spans:
            ax.axvspan(a, b, color="#cccccc", alpha=0.25)

        # Draw horizontal segments per pick at y = round number, with round labels
        for s_dt, e_dt, r in segs:
            ax.hlines(r, s_dt, e_dt, colors=user_color[user], linewidth=6)
            try:
                mid_dt = s_dt + (e_dt - s_dt) / 2
            except Exception:
                mid_dt = e_dt
            ax.text(
                mid_dt,
                r - 0.15,
                f"R{r}",
                ha="center",
                va="bottom",
                fontsize=10,
                color=user_color[user],
            )

        # Axes formatting
        ax.set_xlim(start_dt, end_dt)
        ax.set_ylim(0.5, max_round + 0.5)
        ax.set_yticks(list(range(1, max_round + 1)))
        ax.set_ylabel("Round")
        ax.set_xlabel("Time (ET)")
        ax.set_title(f"{user} – Draft timeline (off-hours shaded)")
        ax.invert_yaxis()

        out_path = os.path.join(target_dir, f"timeline_{user}.png")
        fig.tight_layout()
        fig.savefig(out_path, dpi=150)
        plt.close(fig)


def run_analysis(input_path: str, output_path: str) -> Dict[str, Any]:
    # Prefer local Poppins if provided; otherwise fall back
    _try_register_local_poppins()
    plt.rcParams["font.family"] = ["Poppins", *FONT_FAMILIES]
    analysis = analyze_draft_times(input_path=input_path)

    base_dir = os.path.dirname(output_path) or os.path.dirname(input_path)
    charts_dir = os.path.join(base_dir, "charts")
    board_dir = charts_dir

    # Build inputs for plotting from analysis result
    picks_for_plot: List[Dict[str, Any]] = analysis.get("picks", [])
    # Reconstruct pauses/resumes from picks' embedded events (already ET annotated)
    pauses_resumes: List[Dict[str, Any]] = []
    for p in picks_for_plot:
        for e in p.get("pause_resume_events", []):
            pauses_resumes.append(
                {
                    "created": e.get("created_epoch_ms", 0),
                    "attachment": {"type": e.get("type")},
                }
            )

    # Generate charts
    _ensure_dir(charts_dir)
    per_user: Dict[str, Dict[str, Any]] = analysis.get("per_user", {})
    _plot_avg_total_by_user(per_user, charts_dir)
    _plot_avg_total_by_user_filtered(per_user, picks_for_plot, charts_dir)
    _plot_pick_times_series(picks_for_plot, pauses_resumes, charts_dir)
    _plot_ranking_filtered(per_user, picks_for_plot, charts_dir)
    _plot_ranking_unfiltered(per_user, charts_dir)
    _plot_user_timelines(picks_for_plot, charts_dir)

    # Generate draft board grid image
    try:
        _generate_draft_board(picks_for_plot, board_dir)
    except Exception:
        pass

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(analysis, f, ensure_ascii=False, separators=(",", ":"))
    return analysis


def _generate_draft_board(picks: List[Dict[str, Any]], out_dir: str) -> str:
    if not picks:
        return ""
    # Determine grid size
    max_round = max(int(p.get("round", 0) or 0) for p in picks)
    num_teams = len(DRAFT_ORDER)

    # Colors and styling
    bg = (4 / 255.0, 6 / 255.0, 21 / 255.0)
    color_by_pos = {
        "RB": (134 / 255.0, 193 / 255.0, 168 / 255.0),
        "TE": (195 / 255.0, 143 / 255.0, 87 / 255.0),
        "WR": (95 / 255.0, 160 / 255.0, 199 / 255.0),
        "QB": (180 / 255.0, 99 / 255.0, 132 / 255.0),
    }

    cell_w, cell_h = 2.6, 1.1
    header_h = 0.6
    fig_w = cell_w * num_teams
    fig_h = cell_h * max_round + header_h
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    ax.set_axis_off()
    _try_register_local_poppins()
    plt.rcParams["font.family"] = ["Poppins", *FONT_FAMILIES]
    plt.rcParams["text.color"] = "white"

    # Build quick lookup: (round, round_pick_no) -> pick dict
    key_to_pick: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for p in picks:
        key_to_pick[
            (int(p.get("round", 0) or 0), int(p.get("round_pick_no", 0) or 0))
        ] = p

    # Column headers with user names
    users = [DRAFT_ORDER[i] for i in range(1, num_teams + 1)]
    # Subtle corner radius and slight gutter to mimic Sleeper styling
    gutter = 0.001
    header_radius = 0.004
    cell_radius = 0.002

    for c in range(num_teams):
        x0 = c / num_teams
        y0 = 1 - (header_h / fig_h)
        w = 1 / num_teams
        h = header_h / fig_h
        header_rect = FancyBboxPatch(
            (x0 + gutter, y0 + gutter),
            w - 2 * gutter,
            h - 2 * gutter,
            boxstyle=f"round,pad=0.002,rounding_size={header_radius}",
            facecolor=bg,
            edgecolor="white",
            linewidth=0.6,
            mutation_aspect=1.0,
        )
        ax.add_patch(header_rect)
        ax.text(
            x0 + w / 2,
            y0 + h / 2,
            users[c],
            ha="center",
            va="center",
            fontsize=_px(20),
            fontweight="bold",
        )

    for r in range(1, max_round + 1):
        # Snake order: odd rounds left->right 1..N, even rounds right->left N..1
        if r % 2 == 1:
            cols = list(range(1, num_teams + 1))
        else:
            cols = list(range(num_teams, 0, -1))

        for c_idx, round_pick_no in enumerate(cols):
            # Grid coordinates with header area reserved and margins
            x0 = c_idx / num_teams
            y0 = 1 - (header_h / fig_h) - (r * (cell_h / fig_h))
            w = 1 / num_teams
            h = cell_h / fig_h

            # Margins: 1px left/right, 2px bottom
            # Convert pixels to figure-relative using the figure pixel size
            dpi = fig.get_dpi()
            px_w = 1.0 / (fig_w * dpi)  # 1px in figure fraction horizontally
            px_h = 1.0 / (fig_h * dpi)  # 1px in figure fraction vertically
            margin_left = 12 * px_w
            margin_right = 12 * px_w
            margin_bottom = 10 * px_h
            margin_top = px_h  # tiny top margin to avoid touching header line

            p = key_to_pick.get((r, round_pick_no))
            # Color by player position
            color = (0.8, 0.8, 0.8)
            position = None
            if p and isinstance(p.get("player"), dict):
                position = p["player"].get("position")
            if position in color_by_pos:
                color = color_by_pos[position]

            rect = FancyBboxPatch(
                (x0 + gutter + margin_left, y0 + gutter + margin_bottom),
                w - 2 * gutter - margin_left - margin_right,
                h - 2 * gutter - margin_top - margin_bottom,
                boxstyle=f"round,pad=0.002,rounding_size={cell_radius}",
                facecolor=color,
                edgecolor=bg,
                linewidth=0.8,
                mutation_aspect=1.0,
            )
            ax.add_patch(rect)

            # Text content: Player and timing
            label_lines: List[str] = []
            if p:
                # Player name (from pre-extracted per_pick block)
                player = p.get("player", {}) or {}
                first = player.get("first_name", "")
                last = player.get("last_name", "")
                pos = player.get("position", "")
                team = player.get("team", "")
                if not team:
                    team = ""

                # Format name as "F. Last" and truncate long names
                fi = (first[:1] + ".") if first else ""
                base_name = (fi + " " + last).strip()
                if len(base_name) >= 13:
                    base_name = base_name[:10] + "..."

                player_line = f"{base_name}  {pos}-{team}({r}.{round_pick_no})".strip()
                label_lines.append(player_line)

                # Timing
                end_et = p.get("created_et", "")
                # Approximate start = end - delta
                delta_ms = int(p.get("time_to_draft_ms", 0))
                end_dt = datetime.fromisoformat(end_et) if end_et else None
                start_dt = end_dt - timedelta(milliseconds=delta_ms) if end_dt else None
                start_str = start_dt.strftime("%a %I:%M:%S %p") if start_dt else ""
                end_str = end_dt.strftime("%a %I:%M:%S %p") if end_dt else ""
                label_lines.append(f"Start: {start_str}")
                label_lines.append(f"End: {end_str}")
                label_lines.append(f"Time Spent: {_format_duration_ms(delta_ms)}")
            else:
                label_lines.append("—")

            # Split title vs details to control font sizes
            title = label_lines[0] if label_lines else ""
            details = "\n".join(label_lines[1:]) if len(label_lines) > 1 else ""

            # Left-align text; player at top with 5px top margin
            cell_height_frac = h - 2 * gutter - margin_top - margin_bottom
            x_text = x0 + gutter + margin_left + 3 * px_w
            y_text_top = y0 + gutter + margin_bottom + cell_height_frac - (5 * px_h)

            title_text = ax.text(
                x_text,
                y_text_top,
                title,
                ha="left",
                va="top",
                fontsize=_px(17),
                color="#022047",
                wrap=False,
                fontweight="bold",
            )
            # Clip title text to the cell patch
            title_text.set_clip_path(rect)

            if details:
                spacing_px = 3
                details_y = y_text_top - ((55 + spacing_px) * px_h)
                details_text = ax.text(
                    x_text,
                    details_y,
                    details,
                    ha="left",
                    va="top",
                    fontsize=_px(16),
                    color="#022047",
                    wrap=True,
                )
                details_text.set_clip_path(rect)

                # Add arrow
                arrow_y = y_text_top - ((200 + spacing_px) * px_h)
                arrow_symbol = "—>" if r % 2 == 1 else "<—"
                arrow_text = ax.text(
                    x_text,
                    arrow_y,
                    arrow_symbol,
                    ha="left",
                    va="bottom",
                    fontsize=_px(18),
                    color="#022047",
                    wrap=True,
                    fontweight="bold",
                )
                arrow_text.set_clip_path(rect)

    _ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "draft_board.png")
    fig.tight_layout(pad=0.6)
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path
