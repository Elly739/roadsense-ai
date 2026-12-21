"""Command-line entry point for RoadSense AI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from roadsense.video import inspect_video


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="roadsense", description="Road video traffic analysis tools")
    commands = parser.add_subparsers(dest="command", required=True)

    inspect = commands.add_parser("inspect", help="inspect a video and write a run manifest")
    inspect.add_argument("video", type=Path, help="path to a prerecorded video")
    inspect.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="parent directory for generated run folders (default: outputs)",
    )

    analyze = commands.add_parser("analyze", help="detect and track vehicles in a video")
    analyze.add_argument("video", type=Path, help="path to a prerecorded video")
    analyze.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="parent directory for generated run folders (default: outputs)",
    )
    analyze.add_argument("--model", default="yolo11n.pt", help="Ultralytics model name or local weights path")
    analyze.add_argument("--confidence", type=float, default=0.25, help="minimum detection confidence")
    analyze.add_argument("--device", default=None, help="inference device, such as cpu or 0 for the first GPU")
    analyze.add_argument(
        "--frame-stride",
        type=int,
        default=1,
        help="process every Nth frame (use 5 or 10 for a faster CPU preview)",
    )
    analyze.add_argument(
        "--max-frames",
        type=int,
        default=0,
        help="stop after this many processed frames; 0 processes the full video",
    )
    analyze.add_argument(
        "--count-line",
        default="0.05,0.65,0.95,0.65",
        help="virtual count line as normalized x1,y1,x2,y2 (default: 0.05,0.65,0.95,0.65)",
    )

    evaluate = commands.add_parser("evaluate-speed", help="compare estimated speeds with reference measurements")
    evaluate.add_argument("manifest", type=Path, help="analysis manifest with calibrated speed estimates")
    evaluate.add_argument("reference_csv", type=Path, help="CSV with track_id,reference_speed_kmh columns")
    evaluate.add_argument("--output", type=Path, help="optional path to save the evaluation JSON report")

    serve = commands.add_parser("serve", help="start the local RoadSense dashboard")
    serve.add_argument("--host", default="127.0.0.1", help="bind address (default: localhost only)")
    serve.add_argument("--port", type=int, default=8000, help="port (default: 8000)")
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        if args.command == "inspect":
            manifest_path = inspect_video(args.video, args.output_dir)
        elif args.command == "analyze":
            from roadsense.tracking import analyze_video

            manifest_path = analyze_video(
                args.video,
                args.output_dir,
                model_name=args.model,
                confidence=args.confidence,
                device=args.device,
                frame_stride=args.frame_stride,
                max_frames=args.max_frames,
                count_line=args.count_line,
            )
        elif args.command == "evaluate-speed":
            from roadsense.evaluation import evaluate_speed

            report = evaluate_speed(args.manifest, args.reference_csv)
            report_json = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(report_json, encoding="utf-8")
            print(report_json, end="")
            return 0
        else:
            try:
                import uvicorn
            except ImportError as exc:
                raise ImportError('the dashboard requires the API dependencies; install them with: python -m pip install -e ".[api]"') from exc
            uvicorn.run("roadsense.api:app", host=args.host, port=args.port, reload=False)
            return 0
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"roadsense: error: {exc}", file=sys.stderr)
        return 2
    except ImportError as exc:
        print(f"roadsense: error: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({"status": "complete", "manifest": str(manifest_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
