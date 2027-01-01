#!/usr/bin/env python3
"""CSV Lens: local CSV inspection, validation and explicit report export."""
import argparse,csv,decimal,html,io,json,sys
from pathlib import Path
from cleaner import Invalid,audit,parse_schema,load_bytes,load_schema,MAX_BYTES,MAX_COLS,MAX_ROWS,NAME
VERSION="0.1.0"
DELIMS={"comma":",","semicolon":";","tab":"\t"}
def inspect_csv(path,delimiter,show_headers=False):
    raw=load_bytes(path,MAX_BYTES);csv.field_size_limit(65536)
    try:
        reader=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),delimiter=delimiter,strict=True)
        head=next(reader,None)
        if not head or len(head)>MAX_COLS or len(head)!=len(set(head)):raise Invalid("Empty, duplicate or excessive headers")
        count=wrong=0
        for row in reader:
            count+=1
            if count>MAX_ROWS:raise Invalid("Record cap exceeded")
            wrong+=len(row)!=len(head)
    except (csv.Error,UnicodeError):raise Invalid("Malformed CSV or invalid UTF-8") from None
    result={"records":count,"column_count":len(head),"wrong_width_records":wrong,"schema_compatible_header_count":sum(NAME.fullmatch(x) is not None for x in head)}
    if show_headers:result["headers"]=head
    return result
def schema_from_specs(specs,group,amount,keys):
    cols=[]
    for spec in specs:
        parts=spec.split(":")
        if len(parts)!=3 or parts[2] not in ("required","optional"):raise Invalid("Column syntax: NAME:text|date|decimal:required|optional")
        cols.append({"name":parts[0],"kind":parts[1],"required":parts[2]=="required"})
    return parse_schema({"columns":cols,"group_by":group,"amount":amount,"dedupe_by":keys})
def read_schema(path):
    return load_schema(path)
def private_summary(s,labels=False):
    return {**{k:v for k,v in s.items() if k!="groups"},"group_count":len(s["groups"]),**({"groups":s["groups"]} if labels else {})}
def make_report(s):
    e=lambda x:html.escape(str(x),quote=True)
    total=s["records"];accepted=s["accepted"];rejected=s["rejected"]
    pct=round(accepted*100/total,1) if total else 0
    risk="Needs review" if rejected else "No rejected records"
    cards=[("Rows checked",total),("Accepted",accepted),("Rejected",rejected),("Accepted total",s["total"])]
    cards_html="".join(f'<div class="metric"><div>{e(k)}</div><strong>{e(v)}</strong></div>' for k,v in cards)
    groups="".join(f'<tr><th scope="row">{e(g["group"])}</th><td>{g["rows"]}</td><td>{e(g["sum"])}</td></tr>' for g in s["groups"]) or '<tr><td colspan="3">No accepted records</td></tr>'
    issues="".join(f'<tr><th scope="row">{e(k)}</th><td>{v}</td></tr>' for k,v in s["issues_by_code"].items()) or '<tr><td colspan="2">No validation issues.</td></tr>'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>CSV Lens · Quality report</title><style>
:root{{color-scheme:light;font:16px/1.55 system-ui,sans-serif;background:#edf4f5;color:#142b36}}*{{box-sizing:border-box}}body{{margin:0}}main{{max-width:1100px;margin:auto;padding:28px 20px 40px}}header{{background:#153943;color:white;border-radius:20px;padding:32px}}.eyebrow{{color:#b5ebd9;font-weight:700;letter-spacing:.12em;font-size:.8rem}}h1{{font-size:clamp(2rem,5vw,3.25rem);margin:.2rem 0;line-height:1.15}}header p{{margin:.6rem 0 0;color:#d5e9eb}}section{{margin-top:24px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:14px}}.metric,.panel{{background:white;border:1px solid #c8dbdd;border-radius:16px;padding:20px}}.metric div{{font-size:.88rem;color:#365964;font-weight:700}}.metric strong{{display:block;font-size:clamp(1.45rem,3vw,2rem);overflow-wrap:anywhere}}.panel h2{{margin:0 0 8px;font-size:1.35rem}}.split{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:16px}}.quality{{display:flex;justify-content:space-between;gap:10px;align-items:baseline}}progress{{width:100%;height:20px;accent-color:#167963}}table{{width:100%;border-collapse:collapse;text-align:left;table-layout:fixed}}th,td{{border-bottom:1px solid #d9e5e6;padding:10px;overflow-wrap:anywhere;vertical-align:top}}thead th{{background:#e5f1ee;color:#224b44}}td:last-child{{font-variant-numeric:tabular-nums}}caption{{text-align:left;color:#3e5963;padding:8px 0;font-size:.9rem}}.warning{{background:#fff4dc;border:1px solid #d7ad51;padding:14px;border-radius:12px;color:#543900}}footer{{margin-top:26px;color:#425a63;overflow-wrap:anywhere;font-size:.85rem}}@media print{{body{{background:white}}header{{background:white;color:#153943;border:1px solid #c8dbdd}}header p,.eyebrow{{color:#153943}}.panel,.metric{{break-inside:avoid}}}}
</style></head><body><main><header><div class="eyebrow">CSV LENS / OFFLINE QUALITY REPORT</div><h1>Know what entered your totals.</h1><p>Approved columns only. Exact decimal aggregation. No network or uploaded data.</p></header><section aria-label="Overview" class="grid">{cards_html}</section><section class="panel" aria-label="Validation result"><div class="quality"><h2>Acceptance rate</h2><strong>{pct:.1f}% · {e(risk)}</strong></div><progress value="{accepted}" max="{max(total,1)}" aria-label="Accepted rows">{pct:.1f}%</progress><p>{rejected} invalid or duplicate rows excluded. {s["ignored_input_columns"]} input columns omitted; {s["neutralized_formula_text_cells"]} formula-like text cells neutralized in CSV.</p></section><section class="split"><div class="panel"><h2>Group summary</h2><table><caption>Accepted rows; approved category labels only.</caption><thead><tr><th scope="col">Category</th><th scope="col">Rows</th><th scope="col">Total</th></tr></thead><tbody>{groups}</tbody></table></div><div class="panel"><h2>Review queue</h2><table><caption>Issue occurrences, not unique rows.</caption><thead><tr><th scope="col">Reason</th><th scope="col">Count</th></tr></thead><tbody>{issues}</tbody></table></div></section><section class="warning"><strong>Privacy &amp; delivery review:</strong> Category labels and selected clean rows can still contain personal data. No rejected raw values are included in issues.csv. Verify that this report may be shared. No automatic PII detection, currency conversion or financial advice.</section><footer><strong>Input fingerprint (SHA-256)</strong><br>{e(s["input_sha256"])}<br>CSV Lens {VERSION} · Local deterministic report</footer></main></body></html>'''
def export_report(dest,res):
    names,rows,errors,s=res
    if s.get('export_identity_collision'):raise Invalid('CSV text escaping collides with a distinct dedupe key or group label; export blocked')
    dest.mkdir(mode=0o700,exist_ok=False)
    for name,header,items in [("cleaned.csv",names,rows),("issues.csv",["record_number","physical_end_line","column","issue_code"],errors)]:
        with (dest/name).open("x",encoding="utf-8",newline="") as f:
            writer=csv.writer(f);writer.writerow(header);writer.writerows(items)
        (dest/name).chmod(0o600)
    for name,contents in [("summary.json",json.dumps(s,ensure_ascii=False,indent=2)+"\n"),("report.html",make_report(s))]:
        with (dest/name).open("x",encoding="utf-8") as f:f.write(contents)
        (dest/name).chmod(0o600)
    marker=dest/"COMPLETE.json"
    # Open exclusively before cleanup becomes our responsibility.
    f=marker.open("x",encoding="utf-8")
    try:
        with f:json.dump({"status":"complete","version":VERSION,"accepted":s["accepted"],"rejected":s["rejected"]},f)
        marker.chmod(0o600)
    except (OSError,ValueError,TypeError):
        marker.unlink(missing_ok=True)
        raise
def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version",action="version",version=VERSION)
    sub=parser.add_subparsers(dest="command",required=True)
    q=sub.add_parser("inspect",help="Read-only shape check; no cell values shown")
    q.add_argument("input",type=Path);q.add_argument("--delimiter",choices=DELIMS,default="comma");q.add_argument("--show-headers",action="store_true",help="Explicitly disclose header names locally")
    q=sub.add_parser("schema",help="Generate validated allowlist JSON to stdout")
    q.add_argument("--column",action="append",required=True,help="NAME:KIND:required|optional");q.add_argument("--group",required=True);q.add_argument("--amount",required=True);q.add_argument("--dedupe",action="append",default=[])
    q=sub.add_parser("audit",help="Read-only validation and aggregate summary")
    q.add_argument("input",type=Path);q.add_argument("--schema",type=Path,required=True);q.add_argument("--delimiter",choices=DELIMS,default="comma");q.add_argument("--export",type=Path);q.add_argument("--allow-group-labels",action="store_true",help="Approve disclosure of category labels locally");q.add_argument("--fail-on-rejected",action="store_true",help="Exit 3 if rejected rows; no export")
    a=parser.parse_args(argv)
    export_complete=False
    try:
        if a.command=="inspect":out=inspect_csv(a.input,DELIMS[a.delimiter],a.show_headers)
        elif a.command=="schema":out=schema_from_specs(a.column,a.group,a.amount,a.dedupe)
        else:
            if a.export is not None and not a.allow_group_labels:raise Invalid("Export requires --allow-group-labels after approving report categories")
            res=audit(a.input,read_schema(a.schema),DELIMS[a.delimiter]);s=res[3]
            out=private_summary(s,a.allow_group_labels)
            if a.fail_on_rejected and s["rejected"]:
                print(json.dumps(out,ensure_ascii=False,indent=2));return 3
            if a.export is not None:
                export_report(a.export,res)
                export_complete=True
                out["export_complete"]=True
        print(json.dumps(out,ensure_ascii=False,indent=2))
    except (Invalid,ValueError,TypeError,OSError,KeyError,decimal.InvalidOperation) as exc:
        if export_complete:
            print("ERROR: Export completed; could not write summary to stdout. Output files retained.",file=sys.stderr);return 2
        print("ERROR: "+(str(exc) if isinstance(exc,Invalid) else "Input/schema/output invalid; no completed export"),file=sys.stderr);return 2
    return 0
if __name__=="__main__":sys.exit(main())
