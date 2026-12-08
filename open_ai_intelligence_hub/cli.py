"""CLI for Open AI Intelligence Hub."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from .catalog import SECTIONS, changes, csv_text, load_snapshot, quote
from .impact import collect, impact_markdown
from .report import research_markdown
from .server import build_server
from .usage import quote_usage


def dump(data):
    return json.dumps(data,indent=2,ensure_ascii=True,sort_keys=True)+"\n"


def main(argv=None):
    p=argparse.ArgumentParser(prog="oaih",description=__doc__)
    p.add_argument("--snapshot",type=Path,help="approved snapshot; default is the bundled catalog")
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("validate")
    export=sub.add_parser("export")
    export.add_argument("output",type=Path)
    diff=sub.add_parser("diff")
    diff.add_argument("--baseline",type=Path,required=True)
    calc=sub.add_parser("quote")
    calc.add_argument("model")
    calc.add_argument("--input",type=int,required=True)
    calc.add_argument("--output",type=int,required=True)
    calc.add_argument("--cached-input",type=int,default=0)
    calc.add_argument("--tier",default="standard")
    usage_calc=sub.add_parser("quote-usage", help="quote a local provider usage JSON object")
    usage_calc.add_argument("model")
    usage_calc.add_argument("--provider",choices=("openai","anthropic"),required=True)
    usage_calc.add_argument("--usage",type=Path,required=True)
    usage_calc.add_argument("--tier",default="standard")
    serve=sub.add_parser("serve")
    serve.add_argument("--port",type=int,default=8765)
    report=sub.add_parser("report")
    report.add_argument("period",choices=("daily","weekly"))
    report.add_argument("--as-of",default=datetime.now(timezone.utc).date().isoformat())
    report.add_argument("--baseline",type=Path,help="approved comparison snapshot")
    report.add_argument("--output",type=Path)
    impact=sub.add_parser("impact")
    impact.add_argument("--repo",required=True)
    impact.add_argument("--month",required=True)
    impact.add_argument("--format",choices=("json","markdown"),default="markdown")
    impact.add_argument("--output",type=Path)
    args=p.parse_args(argv)
    try:
        if args.command=="impact":
            stats=collect(args.repo,args.month)
            output=dump(stats) if args.format=="json" else impact_markdown(stats)
        else:
            data=load_snapshot(args.snapshot)
            if args.command=="validate":
                output=dump({"snapshot_date":data["snapshot_date"],"counts":{s:len(data[s]) for s in SECTIONS}})
            elif args.command=="export":
                args.output.mkdir(parents=True,exist_ok=True)
                (args.output/"catalog.json").write_text(dump(data),encoding="utf-8")
                for section in SECTIONS:
                    (args.output/f"{section}.csv").write_text(csv_text(data,section),encoding="utf-8",newline="")
                return 0
            elif args.command=="diff":
                output=dump(changes(load_snapshot(args.baseline),data))
            elif args.command=="quote":
                output=dump(quote(data,args.model,args.input,args.output,args.cached_input,args.tier))
            elif args.command=="quote-usage":
                usage=json.loads(args.usage.read_text(encoding="utf-8"))
                output=dump(quote_usage(data,args.provider,args.model,usage,args.tier))
            elif args.command=="serve":
                with build_server(data,args.port) as server:
                    print(f"Listening on http://127.0.0.1:{server.server_port}",flush=True)
                    try:
                        server.serve_forever()
                    except KeyboardInterrupt:
                        pass
                return 0
            elif args.command=="report":
                baseline=load_snapshot(args.baseline) if args.baseline else None
                output=research_markdown(data,args.period,args.as_of,baseline)
        if args.command in {"report","impact"} and args.output:
            args.output.write_text(output,encoding="utf-8")
        else:
            if hasattr(sys.stdout,"reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            print(output,end="")
        return 0
    except (ValueError,OSError,KeyError,TypeError) as exc:
        p.exit(2,f"oaih: {exc}\n")


if __name__=="__main__":
    raise SystemExit(main())
