"""Command-line interface. Exit codes: 0 pass, 1 contract/diff failure, 2 input error."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .adapters import (
    ConversionRejected,
    convert_external,
    convert_mcp_detailed,
)
from .corpus import render_verification_json, render_verification_text, verify_manifest
from .generator import generate_cases, write_generated_suite
from .models import InputError, load_contract, load_trace
from .probe import probe_stop, render_probe_json, render_probe_text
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

    probe = subparsers.add_parser(
        "probe", help="sweep one recorded stop across a bounded timing grid"
    )
    probe.add_argument("trace", metavar="TRACE")
    probe.add_argument("--contract", required=True, metavar="CONTRACT")
    probe.add_argument("--event-id", required=True, metavar="STOP_ID")
    probe.add_argument("--min-delta-ms", required=True, type=int, metavar="N")
    probe.add_argument("--max-delta-ms", required=True, type=int, metavar="N")
    probe.add_argument("--step-ms", required=True, type=int, metavar="N")
    probe.add_argument("--format", choices=("text", "json"), default="text")
    probe.add_argument("--output", metavar="PATH", help="also write the probe report to PATH")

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
    convert.add_argument(
        "--mcp-full-session",
        action="store_true",
        help="accept known MCP lifecycle messages and record them in the conversion report",
    )
    convert.add_argument(
        "--risk-policy",
        choices=("explicit", "read-only-hint"),
        default="explicit",
        help="MCP risk/observation enrichment policy; read-only-hint requires --mcp-full-session",
    )
    convert.add_argument(
        "--conversion-report",
        metavar="PATH",
        help="write deterministic per-message kept/skipped/rejected decisions (MCP only)",
    )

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

        if args.command == "probe":
            events = load_trace(args.trace)
            contract = load_contract(args.contract)
            result = probe_stop(
                events,
                contract,
                args.event_id,
                args.min_delta_ms,
                args.max_delta_ms,
                args.step_ms,
            )
            output = render_probe_json(result) if args.format == "json" else render_probe_text(result)
            if args.output:
                write_output(output, args.output)
            sys.stdout.write(output)
            return 0 if result["passed"] else 1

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
            conversion = None
            if args.adapter == "desktop":
                if args.mcp_full_session or args.risk_policy != "explicit" or args.conversion_report:
                    raise InputError(
                        "--mcp-full-session, --risk-policy and --conversion-report are MCP-only options"
                    )
                converted = convert_external(args.input, "desktop")
            elif args.mcp_full_session or args.conversion_report:
                if args.risk_policy != "explicit" and not args.mcp_full_session:
                    raise InputError("--risk-policy read-only-hint requires --mcp-full-session")
                conversion = convert_mcp_detailed(
                    args.input,
                    full_session=args.mcp_full_session,
                    risk_policy=args.risk_policy,
                )
                converted = conversion.events
            else:
                converted = convert_external(args.input, "mcp")
            write_trace(converted, args.output_trace)
            if conversion is not None and args.conversion_report:
                write_output(render_json(conversion.report()), args.conversion_report)
            audit_note = ""
            if conversion is not None:
                summary = conversion.report()["summary"]
                audit_note = (
                    f" [kept={summary['kept']}, skipped={summary['skipped']}, "
                    f"rejected={summary['rejected']}]"
                )
            sys.stdout.write(
                f"Converted {len(converted)} events with the {args.adapter} adapter{audit_note}; "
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
    except ConversionRejected as exc:
        report_note = ""
        report_path = getattr(args, "conversion_report", None)
        if report_path:
            try:
                write_output(render_json(exc.report()), report_path)
                report_note = f"; rejection report written to {report_path}"
            except InputError as output_exc:
                sys.stderr.write(f"error: {exc}; additionally, {output_exc}\n")
                return 2
        sys.stderr.write(f"error: {exc}{report_note}\n")
        return 2
    except InputError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    return 2


def entrypoint() -> None:
    raise SystemExit(main())
