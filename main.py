import argparse
import json
import os
from typing import Any

from sleeperdraft.analysis import run_analysis
from sleeperdraft.chat_extract import aggregate_chat
from sleeperdraft.json_extract import aggregate_picks


def cmd_extract_picks(args: argparse.Namespace) -> None:
    input_dir = args.input_dir
    output_path = args.output
    total = aggregate_picks(input_dir=input_dir, output_path=output_path)
    print(json.dumps({"status": "ok", "written": total, "output": output_path}))


def cmd_analyze(args: argparse.Namespace) -> None:
    result: Any = run_analysis(input_path=args.input, output_path=args.output)
    print(len(result))


def cmd_extract_chat(args: argparse.Namespace) -> None:
    total, unknown_types = aggregate_chat(
        input_dir=args.input_dir, output_path=args.output
    )
    output = {
        "status": "ok",
        "written": total,
        "output": args.output,
    }
    if unknown_types:
        output["unknown_types"] = unknown_types
    print(json.dumps(output))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sleeperdraft", description="SleeperDraft CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Add pick extract command
    # Used to aggregate all pick lists into a single JSON file
    pick_extract_cmd = sub.add_parser(
        "extract", help="Aggregate draft pick messages from segmented JSON files"
    )
    pick_extract_cmd.add_argument(
        "--input-dir",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "inputs",
            "segmentedJsons",
        ),
        help="Directory containing pick json files to aggregate (e.g. pick_list_1.json, pick_list_2.json, etc.)",
    )
    pick_extract_cmd.add_argument(
        "--output",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "outputs",
            "all_picks.json",
        ),
        help="Path to write consolidated picks JSON",
    )
    pick_extract_cmd.set_defaults(func=cmd_extract_picks)

    # Add analyze command
    # Used to run analysis on the consolidated picks JSON file
    analyze_cmd = sub.add_parser(
        "analyze", help="Run analysis on consolidated picks JSON"
    )
    analyze_cmd.add_argument(
        "--input",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "outputs",
            "all_chat.json",
        ),
        help="Path to consolidated picks JSON",
    )
    analyze_cmd.add_argument(
        "--output",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "outputs",
            "all_picks_analysis.json",
        ),
        help="Path to write analyzed pick data JSON",
    )
    analyze_cmd.set_defaults(func=cmd_analyze)

    # Add extract-chat command
    # Used to aggregate all chat messages into a single JSON file
    extract_chat_cmd = sub.add_parser(
        "extract-chat",
        help="Aggregate chat messages (pause/resume/pick/autopick) into JSON",
    )
    extract_chat_cmd.add_argument(
        "--input-dir",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "inputs",
            "segmentedJsons",
        ),
        help="Directory containing chat json files to aggregate (e.g. pick_list_1.json, pick_list_2.json, etc.)",
    )
    extract_chat_cmd.add_argument(
        "--output",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "outputs",
            "all_chat.json",
        ),
        help="Path to write consolidated chat JSON",
    )
    extract_chat_cmd.set_defaults(func=cmd_extract_chat)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
