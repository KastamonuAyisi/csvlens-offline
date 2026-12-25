#!/usr/bin/env python3
"""Offline allowlist CSV cleaner and deterministic summary, Python 3.9+."""
import argparse, csv, decimal, hashlib, html, io, json, re, sys
from collections import Counter,defaultdict
from datetime import date
from pathlib import Path
MAX_BYTES=16*1024*1024
MAX_ROWS=100000
MAX_COLS=100
MAX_TEXT=200
NAME=re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,39}$')
NUM=re.compile(r'^-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,4})?$')
FORMULA=re.compile(r'^[\s\u200b\ufeff]*[=+\-@]')
CONTROLS=re.compile(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]')
class Invalid(Exception): pass
def load_bytes(path,cap):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>cap:raise Invalid('input missing, symlink or exceeds size cap')
    # A regular file can grow after stat(); bound the actual read, not just its initial size.
    with path.open('rb') as stream:data=stream.read(cap+1)
    if len(data)>cap:raise Invalid('input exceeds cap')
    return data
def reject_duplicate_keys(pairs):
    obj={}
    for key,value in pairs:
        if key in obj:raise Invalid('duplicate schema key')
        obj[key]=value
    return obj
def load_schema(path):
    raw=load_bytes(path,65536).decode('utf-8-sig')
    try:schema=json.loads(raw,object_pairs_hook=reject_duplicate_keys)
    except RecursionError:raise Invalid('schema nesting too deep') from None
    return parse_schema(schema)
def parse_schema(raw):
    if not isinstance(raw,dict) or set(raw)!={'columns','group_by','amount','dedupe_by'}:raise Invalid('schema keys invalid')
    cols=raw['columns']; required={'name','kind','required'}
    if not isinstance(cols,list) or not 2<=len(cols)<=MAX_COLS:raise Invalid('schema column count invalid')
    names=set()
    for c in cols:
        if not isinstance(c,dict) or set(c)!=required or not isinstance(c['name'],str) or not NAME.fullmatch(c['name']) or c['kind'] not in ('text','date','decimal') or type(c['required']) is not bool:raise Invalid('schema column invalid')
        if c['name'] in names:raise Invalid('duplicate schema column')
        names.add(c['name'])
    by={c['name']:c for c in cols}
    if raw['group_by'] not in names or raw['amount'] not in names or raw['group_by']==raw['amount'] or by[raw['group_by']]['kind']!='text' or by[raw['amount']]['kind']!='decimal' or not all(by[k]['required'] for k in (raw['group_by'],raw['amount'])):raise Invalid('group/amount must be required text/decimal')
    keys=raw['dedupe_by']
    if not isinstance(keys,list) or not all(isinstance(k,str) and k in names and by[k]['required'] for k in keys) or len(keys)!=len(set(keys)):raise Invalid('dedupe keys invalid')
    return raw
def normalized(raw,c):
    s=raw.strip()
    if not s:
        if c['required']:raise Invalid('required')
        return ''
    if CONTROLS.search(raw):raise Invalid('control_character')
    if c['kind']=='text':
        if len(s)>MAX_TEXT:raise Invalid('text_too_long')
        # CSV formula markers are neutralized only at export, including whitespace.
        return s
    if c['kind']=='date':
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):raise Invalid('invalid_date')
        try:return date.fromisoformat(s).isoformat()
        except ValueError:raise Invalid('invalid_date')
    if not NUM.fullmatch(s):raise Invalid('invalid_decimal')
    v=decimal.Decimal(s);return format(v.normalize(),'f') if v else '0'
def safe_cell(s,c):
    if c['kind']=='text' and FORMULA.match(s):return "'"+s
    return s
def audit(src,schema,delimiter=','):
    schema=parse_schema(schema)
    payload=load_bytes(src,MAX_BYTES)
    cols=schema['columns']; names=[c['name'] for c in cols]
    rows=[]; errors=[]; counts=Counter(); grouped=defaultdict(lambda:[0,decimal.Decimal(0)])
    seen=set(); processed=0; neutral=0
    exported_keys=set();exported_groups=set();identity_collision=False
    csv.field_size_limit(65536)
    try:
        with io.StringIO(payload.decode('utf-8-sig'),newline='') as f:
            reader=csv.reader(f,delimiter=delimiter,strict=True)
            head=next(reader,None)
            if not head or len(head)>MAX_COLS or len(head)!=len(set(head)) or not all(n in head for n in names):raise Invalid('header empty/duplicate or schema columns missing')
            indexes={n:head.index(n) for n in names};ignored=len(head)-len(names)
            for record in reader:
                processed+=1
                if processed>MAX_ROWS:raise Invalid('record count exceeds cap')
                line=reader.line_num
                if len(record)!=len(head):
                    errors.append((processed,line,'row','wrong_column_count'));counts['wrong_column_count']+=1;continue
                vals={}; rejected=False
                for c in cols:
                    n=c['name']
                    try:vals[n]=normalized(record[indexes[n]],c)
                    except Invalid as e:
                        code=str(e);errors.append((processed,line,n,code));counts[code]+=1;rejected=True
                if rejected:continue
                keys=schema['dedupe_by']
                key=tuple(vals[k] for k in keys)
                if keys and key in seen:
                    errors.append((processed,line,'row','duplicate_key'));counts['duplicate_key']+=1;continue
                if keys:seen.add(key)
                exported=[safe_cell(vals[c['name']],c) for c in cols]
                neutral+=sum(a!=vals[c['name']] for a,c in zip(exported,cols))
                exported_by_name=dict(zip(names,exported))
                if keys:
                    export_key=tuple(exported_by_name[k] for k in keys)
                    if export_key in exported_keys:identity_collision=True
                    exported_keys.add(export_key)
                group_key=vals[schema['group_by']]
                if group_key not in grouped:
                    export_group=exported_by_name[schema['group_by']]
                    if export_group in exported_groups:identity_collision=True
                    exported_groups.add(export_group)
                rows.append(exported)
                g=grouped[group_key];g[0]+=1;g[1]+=decimal.Decimal(vals[schema['amount']])
    except (csv.Error,UnicodeError) as e:raise Invalid('CSV syntax or UTF-8 invalid; no partial report')
    # report uses aggregate group values only; approved group column must be non-PII.
    groups=[{'group':key,'rows':grouped[key][0],'sum':format(grouped[key][1],'f')} for key in sorted(grouped)]
    summary={'schema_version':1,'input_sha256':hashlib.sha256(payload).hexdigest(),'records':processed,'accepted':len(rows),'rejected':processed-len(rows),'ignored_input_columns':ignored,'neutralized_formula_text_cells':neutral,'issues_by_code':dict(sorted(counts.items())),'total':format(sum((decimal.Decimal(g['sum']) for g in groups),decimal.Decimal(0)),'f'),'groups':groups}
    if identity_collision:summary['export_identity_collision']=True
    return names,rows,errors,summary
def make_html(s):
    e=html.escape
    cards=[('Input rows',s['records']),('Accepted',s['accepted']),('Rejected',s['rejected']),('Total',s['total'])]
    cards_html=''.join('<div class="card"><span>'+label+'</span><strong>'+e(str(v))+'</strong></div>' for label,v in cards)
    gr=''.join('<tr><th scope="row">'+e(g['group'])+'</th><td>'+str(g['rows'])+'</td><td>'+e(g['sum'])+'</td></tr>' for g in s['groups']) or '<tr><td colspan="3">No accepted records</td></tr>'
    err=''.join('<tr><th scope="row">'+e(k)+'</th><td>'+str(v)+'</td></tr>' for k,v in s['issues_by_code'].items()) or '<tr><td colspan="2">No issues</td></tr>'
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CSV quality and summary</title><style>
:root{color-scheme:light;font-family:system-ui,sans-serif;color:#142b36;background:#eef4f5}*{box-sizing:border-box}body{margin:0}main{max-width:980px;margin:auto;padding:32px 16px}header{border-bottom:3px solid #11776a;padding-bottom:12px}h1{font-size:clamp(1.7rem,4vw,2.6rem);margin:0}p{line-height:1.5}section{margin-top:28px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px}.card,table{background:white;border:1px solid #c9d7d9;border-radius:12px}.card{padding:16px;overflow-wrap:anywhere}.card span{display:block;color:#3a5059;font-size:.9rem}.card strong{font-size:1.6rem}table{width:100%;border-spacing:0;text-align:left;table-layout:fixed;overflow:hidden}th,td{padding:12px;overflow-wrap:anywhere;border-bottom:1px solid #d7e2e5}thead{background:#d9ebe7}caption{text-align:left;padding:8px 0;color:#334d55}small{overflow-wrap:anywhere;display:block}a:focus{outline:3px solid #005aaf}footer{margin-top:28px;border-top:1px solid #c9d7d9;padding-top:12px}</style><main><header><h1>CSV quality &amp; summary</h1><p>Offline, deterministic results. Invalid and duplicate records were excluded from totals.</p></header><section aria-label="Overview"><div class="grid">"""+cards_html+"""</div></section><section><h2>Group summary</h2><table><caption>Accepted records grouped by the approved category field; totals use exact decimal arithmetic.</caption><thead><tr><th scope="col">Group</th><th scope="col">Rows</th><th scope="col">Total</th></tr></thead><tbody>"""+gr+"""</tbody></table></section><section><h2>Validation issues</h2><table><caption>Issue occurrences; a rejected record can contain multiple issues.</caption><thead><tr><th scope="col">Issue code</th><th scope="col">Count</th></tr></thead><tbody>"""+err+"""</tbody></table><p>Ignored input columns: """+str(s['ignored_input_columns'])+""". Formula-like text cells escaped in CSV: """+str(s['neutralized_formula_text_cells'])+""". No rejected cell values included in the issue log.</p></section><footer><small>Source SHA-256: """+e(s['input_sha256'])+"""</small><p>Not a financial audit. Category labels must be approved for sharing; no automatic PII recognition is claimed.</p></footer></main></html>"""
def write_results(dest,names,rows,errors,summary):
    if summary.get('export_identity_collision'):raise Invalid('CSV text escaping collides with a distinct dedupe key or group label; export blocked')
    dest.mkdir(mode=0o700,exist_ok=False)
    for name,header,items in [('cleaned.csv',names,rows),('issues.csv',['record_number','physical_end_line','column','issue_code'],errors)]:
        p=dest/name
        with p.open('x',encoding='utf-8',newline='') as f:
            w=csv.writer(f);w.writerow(header);w.writerows(items)
        p.chmod(0o600)
    for name,contents in [('summary.json',json.dumps(summary,indent=2,ensure_ascii=False)+'\n'),('report.html',make_html(summary))]:
        p=dest/name
        with p.open('x',encoding='utf-8') as f:f.write(contents)
        p.chmod(0o600)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path);p.add_argument('schema',type=Path);p.add_argument('output',type=Path);p.add_argument('--delimiter',choices=[',',';','\t'],default=',');a=p.parse_args()
    try:
        schema=load_schema(a.schema);res=audit(a.input,schema,a.delimiter)
        write_results(a.output,*res)
    except (Invalid,ValueError,TypeError,OSError) as e:
        # Never print raw values, file paths or Python error messages.
        print('ERROR: '+(str(e) if isinstance(e,Invalid) else 'invalid schema/input/output or existing output folder'),file=sys.stderr);return 2
    print('Accepted:',res[3]['accepted'],'Rejected:',res[3]['rejected'],'Results saved locally')
    return 0
if __name__=='__main__':sys.exit(main())
