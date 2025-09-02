import json
import os
from typing import Any, Dict, List


def load_json_file(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def extract_pick_messages(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    messages: List[Dict[str, Any]] = []

    data = doc.get("data", {})

    containers: List[List[Dict[str, Any]]] = []
    if isinstance(data.get("messages"), list):
        containers.append(data["messages"])
    if isinstance(data.get("latest"), list):
        containers.append(data["latest"])

    for container in containers:
        for message in container:
            attachment = message.get("attachment", {})
            attachment_type = attachment.get("type")
            attachment_data = attachment.get("data", {})
            pick_type = attachment_data.get("pick_type")

            if pick_type == "user_pick" or attachment_type == "draft_pick":
                messages.append(message)

    return messages


def aggregate_picks(input_dir: str, output_path: str) -> int:
    file_count = 0
    for file in os.listdir(input_dir):
        if file.startswith("pick_list_") and file.endswith(".json"):
            file_count += 1

    input_files = [
        os.path.join(input_dir, f"pick_list_{i}.json") for i in range(1, file_count + 1)
    ]

    all_messages: List[Dict[str, Any]] = []

    for path in input_files:
        if not os.path.exists(path):
            continue
        try:
            doc = load_json_file(path)
        except Exception:
            continue
        all_messages.extend(extract_pick_messages(doc))

    all_messages.sort(key=lambda m: m.get("created", 0))

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(
            {"messages": all_messages}, f, ensure_ascii=False, separators=(",", ":")
        )

    return len(all_messages)
