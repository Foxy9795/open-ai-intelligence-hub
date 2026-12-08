"""Read-only local REST API. Does not proxy requests to providers."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, urlsplit
from .catalog import SECTIONS, quote, validate


def handler_for(snapshot):
    class Handler(BaseHTTPRequestHandler):
        def answer(self, status, result):
            data = json.dumps(result, ensure_ascii=True).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            req = urlsplit(self.path)
            table = req.path.removeprefix("/v1/")
            if req.path=="/health":
                return self.answer(200,{"status":"ok","snapshot_date":snapshot["snapshot_date"]})
            if not req.path.startswith("/v1/") or table not in (*SECTIONS,"quote"):
                return self.answer(404,{"error":"unknown route"})
            try:
                args = parse_qs(req.query,max_num_fields=8,keep_blank_values=True)
                if any(len(v)!=1 for v in args.values()):
                    raise ValueError("query parameters cannot be repeated")
                flat = {k:v[0] for k,v in args.items()}
                if table=="quote":
                    if flat.keys()-{"model","input","output","cached_input","tier"}:
                        raise ValueError("unknown quote parameter")
                    return self.answer(200,quote(snapshot,flat["model"],int(flat["input"]),int(flat["output"]),
                                                 int(flat.get("cached_input","0")),flat.get("tier","standard")))
                if flat.keys()-{"provider"}:
                    raise ValueError("unknown table parameter")
                items = snapshot[table]
                if "provider" in flat:
                    if table not in {"models","apis","rates"}:
                        raise ValueError("provider filter available for models, APIs, and rates only")
                    models = {m["id"]:m["provider"] for m in snapshot["models"]}
                    items = [x for x in items if x.get("provider",models.get(x.get("model_id")))==flat["provider"]]
                return self.answer(200,{"snapshot_date":snapshot["snapshot_date"],"items":items})
            except (ValueError, KeyError) as exc:
                return self.answer(400,{"error": str(exc)})
    return Handler


def build_server(snapshot, port=8765):
    validate(snapshot)
    return ThreadingHTTPServer(("127.0.0.1",port),handler_for(snapshot))
