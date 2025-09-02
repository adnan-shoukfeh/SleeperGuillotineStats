import json
import os
from typing import Any, Dict, List, Set, Tuple

ALLOWED_ATTACHMENT_TYPES: Set[str] = {
    "draft_pause",
    "draft_resume",
    "draft_pick",
    "autopick",
}


def _sanitize_message(message: Dict[str, Any]) -> Dict[str, Any]:
    # Create a shallow copy to avoid mutating original data structure
    m = dict(message)

    # Remove top-level fields
    for k in (
        "text_map",
        "user_reactions",
        "pinned",
        "reactions",
        "author_avatar",
        "author_display_name",
        "author_id",
        "author_is_bot",
        "author_real_name",
        "author_role_id",
    ):
        if k in m:
            m.pop(k, None)

    # Remove nested fields from player inside pick_data, if present
    try:
        player = (
            m.get("attachment", {})
            .get("data", {})
            .get("pick_data", {})
            .get("player", {})
        )
        if isinstance(player, dict):
            for pk in ("team_abbr", "team_changed_at"):
                if pk in player:
                    player.pop(pk, None)
    except Exception:
        # If structure is not as expected, just skip nested removals
        pass

    return m


def _iter_message_containers(doc: Dict[str, Any]) -> List[List[Dict[str, Any]]]:
    containers: List[List[Dict[str, Any]]] = []
    data = doc.get("data", {})
    if isinstance(data.get("messages"), list):
        containers.append(data["messages"])
    if isinstance(data.get("latest"), list):
        containers.append(data["latest"])
    return containers


def _load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def aggregate_chat(input_dir: str, output_path: str) -> Tuple[int, List[str]]:
    file_count = 0
    for file in os.listdir(input_dir):
        if file.startswith("pick_list_") and file.endswith(".json"):
            file_count += 1

    input_files = [
        os.path.join(input_dir, f"pick_list_{i}.json") for i in range(1, file_count + 1)
    ]

    included: List[Dict[str, Any]] = []
    seen_types: Set[str] = set()

    for path in input_files:
        if not os.path.exists(path):
            continue
        try:
            doc = _load_json(path)
        except Exception:
            continue

        for container in _iter_message_containers(doc):
            for msg in container:
                att = msg.get("attachment", {})
                att_type = att.get("type")
                if att_type is not None:
                    seen_types.add(att_type)

                # Include if attachment.type matches allowed set
                if att_type in ALLOWED_ATTACHMENT_TYPES:
                    included.append(_sanitize_message(msg))

    # Sort by created ascending for chronological order
    included.sort(key=lambda m: m.get("created", 0))

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump({"messages": included}, f, ensure_ascii=False, separators=(",", ":"))

    unknown_types = sorted(t for t in seen_types if t not in ALLOWED_ATTACHMENT_TYPES)
    return len(included), unknown_types
