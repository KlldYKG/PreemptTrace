"""Command-line interface. Exit codes: 0 pass, 1 contract/diff failure, 2 input error."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .adapters import convert_external
from .corpus import render_verification_json, render_verification_text, verify_manifest
from .generator import generate_cases, write_generated_suite
from .models import InputError, load_contract, load_trace
from .replay import shift_stop, write_trace
from .report import (
    build_report,
    diff_reports,
    load_report,
    render_diff_text,
    render_json,
    render_sarif,
    render_text,
    write_output,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="preempttrace",
        description="Check streaming-agent temporal contracts and shift recorded stop timing.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="check a JSONL trace against a JSON contract")
    check.add_argument("trace", metavar="TRACE")
    check.add_argument("--contract", required=True, metavar="CONTRACT")
    check.add_argument("--format", choices=("text", "json", "sarif"), default="text")
    check.add_argument("--output", metavar="PATH", help="also write the report to PATH")

    shift = subparsers.add_parser("shift", help="shift one recorded stop event without rerunning an agent")
    shift.add_argument("trace", metavar="TRACE")
    shift.add_argument("--event-id", required=True, metavar="STOP_ID")
    shift.add_argument("--delta-ms", required=True, type=int, metavar="N")
    shift.add_argument("--output-trace", required=True, metavar="PATH")

    diff = subparsers.add_parser("diff", help="block only violations newly introduced versus a baseline")
    diff.add_argument("baseline_report", metavar="BASELINE_REPORT")
    diff.add_argument("candidate_report", metavar="CANDIDATE_REPORT")
    diff.add_argument("--format", choices=("text", "json"), default="text")
    diff.add_argument("--output", metavar="PATH", help="also write the diff report to PATH")

    generate = subparsers.add_parser("generate", help="generate a deterministic synthetic contract test suite")
    generate.add_argument("--contract", required=True, metavar="CONTRACT")
    generate.add_argument("--seed", required=True, type=int, metavar="N")
    generate.add_argument("--count", required=True, type=int, metavar="N")
    generate.add_argument("--output-dir", required=True, metavar="PATH")

    convert = subparsers.add_parser("convert", help="convert an allow-listed Desktop or MCP input trace")
    convert.add_argument("input", metavar="INPUT")
    convert.add_argument("--adapter", required=True, choices=("desktop", "mcp"))
    convert.add_argument("--output-trace", required=True, metavar="PATH")

    verify = subparsers.add_parser("verify", help="verify a trace corpus against stored expectations")
    verify.add_argument("manifest", metavar="MANIFEST")
    verify.add_argument("--contract", required=True, metavar="CONTRACT")
    verify.add_argument(
        "--require-reviewed",
        action="store_true",
        help="require every case to have an approved review with a reviewer",
    )
    verify.add_argument("--format", choices=("text", "json"), default="text")
    verify.add_argument("--output", metavar="PATH", help="also write the verification report to PATH")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            events = load_trace(args.trace)
            contract = load_contract(args.contract)
            report = build_report(events, contract)
            if args.format == "json":
                output = render_json(report)
            elif args.format == "sarif":
                output = render_sarif(report)
            else:
                output = render_text(report)
            if args.output:
                write_output(output, args.output)
            sys.stdout.write(output)
            return 0 if report["passed"] else 1

        if args.command == "shift":
            events = load_trace(args.trace)
            shifted = shift_stop(events, args.event_id, args.delta_ms)
            original = next(event.t_ms for event in events if event.event_id == args.event_id)
            write_trace(shifted, args.output_trace)
            new_t_ms = original + args.delta_ms
            sys.stdout.write(
                f"Shifted stop {args.event_id!r}: {original} -> {new_t_ms} ms; "
                f"wrote {args.output_trace}\n"
                "Schedule-only replay: no model or real action was executed.\n"
            )
            return 0

        if args.command == "diff":
            baseline = load_report(args.baseline_report)
            candidate = load_report(args.candidate_report)
            diff = diff_reports(baseline, candidate)
            output = render_json(diff) if args.format == "json" else render_diff_text(diff)
            if args.output:
                write_output(output, args.output)
            sys.stdout.write(output)
            return 0 if diff["passed"] else 1

        if args.command == "generate":
            contract = load_contract(args.contract)
            cases = generate_cases(contract, args.seed, args.count)
            write_generated_suite(cases, contract, args.seed, args.output_dir)
            sys.stdout.write(
                f"Generated {len(cases)} deterministic synthetic traces in {args.output_dir}; "
                "manifest.json contains expected results.\n"
            )
            return 0

        if args.command == "convert":
            converted = convert_external(args.input, args.adapter)
            write_trace(converted, args.output_trace)
            sys.stdout.write(
                f"Converted {len(converted)} events with the {args.adapter} adapter; "
                f"wrote {args.output_trace}\n"
            )
            return 0

        if args.command == "verify":
            contract = load_contract(args.contract)
            result = verify_manifest(args.manifest, contract, require_reviewed=args.require_reviewed)
            output = render_verification_json(result) if args.format == "json" else render_verification_text(result)
            if args.output:
                write_output(output, args.output)
            sys.stdout.write(output)
            return 0 if result["passed"] else 1

        parser.error(f"unknown command {args.command}")
    except InputError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    return 2


def entrypoint() -> None:
    raise SystemExit(main())
