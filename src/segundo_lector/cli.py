"""Command line entry point."""

import argparse
import json
import sys
from pathlib import Path

from segundo_lector import __version__
from segundo_lector.analyze import analyze
from segundo_lector.eval import ArmConfig, run_arm
from segundo_lector.gold import load_gold, verify_gold
from segundo_lector.ingest import ingest_maildir, read_jsonl, write_jsonl
from segundo_lector.pipeline import PipelineConfig, run_pipeline
from segundo_lector.scope import DEFAULT_CAP, Scope, build_bundle, select, write_manifest


def _cmd_ingest(args: argparse.Namespace) -> int:
    result = ingest_maildir(Path(args.maildir))
    out = Path(args.out)
    count = write_jsonl(result["messages"], out)
    print(f"files={result['files']} messages={count} out={out}")
    return 0


def _cmd_scope(args: argparse.Namespace) -> int:
    emails = read_jsonl(Path(args.emails))
    scope = Scope(
        name=args.name,
        custodians=tuple(args.custodians.split(",")) if args.custodians else None,
        date_from=args.date_from,
        date_to=args.date_to,
        keywords=tuple(args.keywords.split(",")) if args.keywords else (),
    )
    selected = select(emails, scope)
    bundle, manifest = build_bundle(selected, cap=args.cap, keywords=scope.keywords)
    if args.bundle:
        Path(args.bundle).write_text(bundle, encoding="utf-8")
    if args.manifest:
        write_manifest(scope, manifest, Path(args.manifest))
    print(
        f"scope={scope.name} selected={len(selected)} included={manifest['messages_included']} "
        f"tokens={manifest['total_tokens']} sha256={manifest['sha256'][:12]}"
    )
    return 0


def _cmd_verify_gold(args: argparse.Namespace) -> int:
    entries = load_gold(Path(args.gold))
    emails = read_jsonl(Path(args.emails))
    result = verify_gold(entries, emails, Path(args.ferc_dir))
    for line in result["passed"]:
        print(f"PASS {line}")
    for line in result["failed"]:
        print(f"FAIL {line}")
    print(f"entries={len(entries)} passed={len(result['passed'])} failed={len(result['failed'])}")
    return 1 if result["failed"] else 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    bundle = Path(args.bundle).read_text(encoding="utf-8")
    result = analyze(
        bundle,
        budget=args.budget,
        max_tokens=args.max_tokens,
        cost_log=Path(args.cost_log) if args.cost_log else None,
    )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"findings={len(result['findings'])} cost=${result['cost']:.4f} "
        f"seconds={result['seconds']} out={args.out}"
    )
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    config = ArmConfig(
        arm=args.arm,
        window=args.window,
        repeats=args.repeats,
        budget=args.budget,
        max_tokens=args.max_tokens,
        reasoning_effort=args.reasoning_effort,
    )
    result = run_arm(
        config,
        Path(args.bundle),
        Path(args.docs),
        Path(args.emails),
        cost_log=Path(args.cost_log),
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"arm={result['arm']} window={result['window']} case_file_tokens~{result['case_file_tokens_estimate']}")
    print("repeat recall precision citations valid accuracy t2_recall cost seconds")
    for run in result["runs"]:
        print(
            f"{run['repeat']} {run['recall']} {run['precision']} {run['citations']} "
            f"{run['citations_valid']} {run['citation_accuracy']} {run['t2_retrieval_recall']} "
            f"${run['cost']:.4f} {run['seconds']}"
        )
    print(f"agreement={result['agreement']} out={out}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    config = PipelineConfig(
        bundle=Path(args.bundle),
        docs=Path(args.docs),
        emails=Path(args.emails),
        out_dir=Path(args.out),
        budget=args.budget,
        max_tokens=args.max_tokens,
    )
    result = run_pipeline(config)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def _cmd_calibrate_build(args: argparse.Namespace) -> int:
    from segundo_lector import calibrate

    if Path(args.docs).is_dir():
        from segundo_lector.folder_room import RoomTooSmall

        try:
            manifest = calibrate.build_from_folder(
                Path(args.docs), Path(args.out_dir), seed=args.seed, pairs=args.pairs,
                decoys=args.decoys)
        except RoomTooSmall as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(
            f"room files={manifest['room']['files']} "
            f"est_tokens_after={manifest['room_est_tokens_after']} "
            f"min_gap_tokens={manifest['min_gap_tokens']} "
            f"pairs={len(manifest['pairs'])} decoys={len(manifest['decoys'])} out={args.out_dir}"
        )
        return 0
    cpt = {"DOC": args.doc_cpt, "MSG": args.msg_cpt}
    manifest = calibrate.build(
        Path(args.emails), Path(args.docs), Path(args.out_dir),
        mailboxes=args.mailboxes.split(",") if args.mailboxes else None,
        date_from=args.date_from, date_to=args.date_to, seed=args.seed, cpt=cpt,
    )
    print(
        f"room messages={manifest['room']['messages_after_noise_filter']} "
        f"est_tokens_after={manifest['room_est_tokens_after']} "
        f"pairs={len(manifest['pairs'])} decoys={len(manifest['decoys'])} out={args.out_dir}"
    )
    return 0


def _cmd_calibrate_score(args: argparse.Namespace) -> int:
    from segundo_lector import calibrate
    from segundo_lector.seeded import dump

    result = calibrate.score_files(
        Path(args.manifest), Path(args.room), [Path(p) for p in args.responses]
    )
    print(dump(result))
    return 0


def _cmd_calibrate_reads(args: argparse.Namespace) -> int:
    from segundo_lector import calibrate
    from segundo_lector.seeded import dump

    if args.reads:
        result = calibrate.run_reads_command(Path(args.room_dir), Path(args.out_dir), args.reads)
    else:
        result = calibrate.score_reads_files(
            Path(args.manifest), Path(args.room), [Path(p) for p in args.responses]
        )
    print(dump(result))
    return 0


def _cmd_calibrate_memo(args: argparse.Namespace) -> int:
    from segundo_lector import calibrate
    from segundo_lector.memo import build_memo
    from segundo_lector.schema import parse_json

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    sources = calibrate.sources_from_items(
        calibrate.items_from_text(Path(args.room).read_text(encoding="utf-8")))
    reads = [parse_json(calibrate.response_text(Path(p))) for p in args.responses]
    text = build_memo(manifest, sources, reads)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"memo written to {args.out}")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deal-proof",
        description=("Deal Proof: before sign-off on a data room, plant known risks in it and score how "
                     "many of them each whole-room diligence read caught."),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=False)

    ingest = sub.add_parser("ingest", help="parse a maildir into JSONL")
    ingest.add_argument("--maildir", required=True)
    ingest.add_argument("--out", required=True)
    ingest.set_defaults(func=_cmd_ingest)

    scope = sub.add_parser("scope", help="select a scope and render a capped bundle")
    scope.add_argument("--emails", required=True)
    scope.add_argument("--name", default="scope")
    scope.add_argument("--custodians")
    scope.add_argument("--date-from")
    scope.add_argument("--date-to")
    scope.add_argument("--keywords")
    scope.add_argument("--cap", type=int, default=DEFAULT_CAP)
    scope.add_argument("--bundle")
    scope.add_argument("--manifest")
    scope.set_defaults(func=_cmd_scope)

    verify = sub.add_parser("verify-gold", help="prove every gold quote resolves")
    verify.add_argument("--gold", required=True)
    verify.add_argument("--emails", required=True)
    verify.add_argument("--ferc-dir", required=True)
    verify.set_defaults(func=_cmd_verify_gold)

    run_analyze = sub.add_parser("analyze", help="run one long-context analysis call")
    run_analyze.add_argument("--bundle", required=True)
    run_analyze.add_argument("--out", required=True)
    run_analyze.add_argument("--budget", type=float, default=2.0)
    run_analyze.add_argument("--max-tokens", type=int, default=4000)
    run_analyze.add_argument("--cost-log", default="results/cost.log")
    run_analyze.set_defaults(func=_cmd_analyze)

    run_eval = sub.add_parser("eval", help="evaluate an arm on the gold set")
    run_eval.add_argument("--arm", choices=["bm25", "savant"], required=True)
    run_eval.add_argument("--window", choices=["64k", "128k", "1m", "full"], default="64k")
    run_eval.add_argument("--repeats", type=int, default=2)
    run_eval.add_argument("--budget", type=float, default=2.0)
    run_eval.add_argument("--max-tokens", type=int, default=32000)
    run_eval.add_argument("--reasoning-effort", default="low", choices=["low", "medium", "high"])
    run_eval.add_argument("--bundle", default="results/bundles/bundle.txt")
    run_eval.add_argument("--docs", default="results/case-docs.json")
    run_eval.add_argument("--emails", default="_data/enron/emails.jsonl")
    run_eval.add_argument("--cost-log", default="results/cost.log")
    run_eval.add_argument("--out", required=True)
    run_eval.set_defaults(func=_cmd_eval)

    run_pipeline_cmd = sub.add_parser("run", help="resumable analyze → verify → report")
    run_pipeline_cmd.add_argument("--bundle", default="results/bundles/bundle.txt")
    run_pipeline_cmd.add_argument("--docs", default="results/case-docs.json")
    run_pipeline_cmd.add_argument("--emails", default="_data/enron/emails.jsonl")
    run_pipeline_cmd.add_argument("--out", required=True)
    run_pipeline_cmd.add_argument("--budget", type=float, default=2.0)
    run_pipeline_cmd.add_argument("--max-tokens", type=int, default=16000)
    run_pipeline_cmd.set_defaults(func=_cmd_run)

    calibrate = sub.add_parser(
        "calibrate", help="plant known two-document risks in a data room and count how many each diligence read catches"
    )
    cal_sub = calibrate.add_subparsers(dest="calibrate_command", required=True)
    cal_build = cal_sub.add_parser("build", help="build the data room, plant the risks, write the manifest")
    cal_build.add_argument("--emails", default="_data/enron/emails.jsonl")
    cal_build.add_argument("--docs", default="results/case-docs.json",
                           help="case-docs.json (built-in room) or your data room as a FOLDER of .txt/.md/.eml files")
    cal_build.add_argument("--pairs", type=int, default=12, help="folder rooms only, 1 to 12")
    cal_build.add_argument("--decoys", type=int, default=6, help="folder rooms only, 0 to 6")
    cal_build.add_argument("--out-dir", required=True)
    cal_build.add_argument("--mailboxes", help="comma-separated mailboxes (default: West desk list)")
    cal_build.add_argument("--date-from", default="2000-05-01")
    cal_build.add_argument("--date-to", default="2001-06-30")
    cal_build.add_argument("--seed", type=int, default=20261213)
    cal_build.add_argument("--msg-cpt", type=float, default=3.70, help="chars per token, mail")
    cal_build.add_argument("--doc-cpt", type=float, default=6.22, help="chars per token, documents")
    cal_build.set_defaults(func=_cmd_calibrate_build)
    cal_score = cal_sub.add_parser("score", help="score saved diligence reads against the planted risks in the manifest")
    cal_score.add_argument("--manifest", required=True)
    cal_score.add_argument("--room", required=True, help="room-after.txt")
    cal_score.add_argument("responses", nargs="+")
    cal_score.set_defaults(func=_cmd_calibrate_score)
    cal_reads = cal_sub.add_parser(
        "reads", help="N identical whole-data-room reads, merged; planted risks caught after 1..N reads"
    )
    cal_reads.add_argument("--reads", type=int, default=0, help="run N live reads (needs the key)")
    cal_reads.add_argument("--room-dir", default="results/calibrate/room")
    cal_reads.add_argument("--out-dir", default="results/calibrate/reads")
    cal_reads.add_argument("--manifest", help="score saved reads instead of running them")
    cal_reads.add_argument("--room", help="room-after.txt (with --manifest)")
    cal_reads.add_argument("responses", nargs="*")
    cal_reads.set_defaults(func=_cmd_calibrate_reads)
    cal_memo = cal_sub.add_parser(
        "memo", help="write a one-page diligence coverage memo for whoever signs off (offline)"
    )
    cal_memo.add_argument("--manifest", required=True)
    cal_memo.add_argument("--room", required=True, help="room-after.txt")
    cal_memo.add_argument("--out", help="write the memo here (default: print it)")
    cal_memo.add_argument("responses", nargs="+")
    cal_memo.set_defaults(func=_cmd_calibrate_memo)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not getattr(args, "func", None):
        build_parser().print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
