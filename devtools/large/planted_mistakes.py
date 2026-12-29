"""20 planted mistakes in a copy of examples/large: what the check of every file finds, what the build finds, what the tests find (docs/stages/s_large.md).

    YUMI_BIN=DIRECTORY python3 devtools/large/planted_mistakes.py [--second] [--check] [NUMBER...]
        DIRECTORY: made by `yumiscript dist` (it has helpers/); about 7 minutes for all, seconds with --check (no build, no tests)
        --second: twenty other mistakes, written down before the checker of YEP-0020 was written
"""
import subprocess,shutil,pathlib,os,sys,tempfile
R=pathlib.Path(__file__).resolve().parents[2]/'examples'/'large'; T=os.environ['YUMI_BIN'].rstrip('/')+'/'
Q=tempfile.mkdtemp(prefix='planted-'); W=pathlib.Path(Q)/'large'
env=dict(os.environ,TMPDIR=Q,YUMI_HELPER_DIR=T+'helpers')
M=[
('misspelled variable','src/sales/orders.yus','let net = sum(by_rate.values())\n    return','let nett = sum(by_rate.values())\n    return'),
('misspelled function of another file','src/sales/orders.yus','money.share(net, rate)','money.shares(net, rate)'),
('text for a number, another file','src/customers/notes.yus','let note = problems.need(db.get("notes", {"id": id}), "note")','let note = problems.need(db.get("notes", {"id": id}), 5)'),
('one argument too many, another file','src/reports/trade.yus','days.later(day, 1))','days.later(day, 1, 2))'),
('argument missing, another file','src/sales/invoices.yus','days.later(day, pay_days)','days.later(day)'),
('wrong argument name','src/reports/warehouse.yus','found.sort(reverse = true)','found.sort(revers = true)'),
('misspelled field of an object','src/web/layout.yus','found.total == 0','found.totl == 0'),
('misspelled method of an object','src/web/pages_sales.yus','let f = a.form()\n    let amount','let f = a.from()\n    let amount'),
('misspelled field in a class','src/core/paging.yus','fn has_previous() -> bool { return self.number > 1 }','fn has_previous() -> bool { return self.numbr > 1 }'),
('forgotten return','src/core/money.yus','return if negative { -cents } else { cents }','if negative { return -cents }'),
('return of the wrong type','src/core/money.yus','if hundredths == 0 { return whole + " %" }','if hundredths == 0 { return rate }'),
('text + number','src/purchases/purchases.yus','f"purchase $id"','"purchase " + id'),
('null used as a row','src/products/products.yus','fn by_id(id: int) { return problems.need(db.get("products", {"id": id}), "product") }','fn by_id(id: int) { return db.get("products", {"id": id}) }'),
('misspelled key of a row','src/stock/stock.yus','let n = move["count"]','let n = move["cuont"]'),
('unused import','src/reports/debts.yus','import "../core/days.yus" as days','import "../core/days.yus" as days\nimport "../core/money.yus" as money'),
('unused variable','src/core/sheet.yus','var lines = [columns','let extra = 5\n    var lines = [columns'),
('code after return','src/people/roles.yus','return _RIGHTS.keys()','return []\n    return _RIGHTS.keys()'),
('change of a constant','src/people/users.yus','if _nobody == "" { _nobody','if _nobody == "" { LEAST_PASSWORD = 3 ; _nobody'),
('wrong object given to a function','src/sales/invoices.yus','fn open_amount(invoice) -> int { return invoice["total"] - paid(invoice["id"]) }','fn open_amount(invoice) -> int { return invoice["total"] - paid(invoice) }'),
('not enough fields for a new object','src/core/problems.yus','throw Problem("missing", 404, "there is no such " + what)','throw Problem("missing", "there is no such " + what)'),
]
SECOND=[
('list method of another language','src/exchange/imports.yus','wrong.add(f"line','wrong.append(f"line'),
('text method of another language','src/core/days.yus','{ return day[:7] }','{ return day.slice(0, 7) }'),
('method without its brackets in a condition','src/api/api.yus','let found = f.whole("count")\n    if not f.good() {','let found = f.whole("count")\n    if not f.good {'),
('self. forgotten','src/core/form.yus','let value = self.raw(name)\n        if value == "" and least','let value = raw(name)\n        if value == "" and least'),
('a number returned where a text is promised','src/core/money.yus','if hundredths == 0 { return whole + " %" }','if hundredths == 0 { return rate div 100 }'),
('a fraction for a whole number, another file','src/demo.yus','"cost": p[4]','"cost": money.share(p[4], 100.5)'),
('two arguments changed places','src/reports/warehouse.yus','days.later(day, -quiet)','days.later(-quiet, day)'),
('a loop over a number','src/core/pdf.yus','for place in range(3)','for place in 3'),
('comparison with a method, not with its answer','src/core/paging.yus','self.number < self.last()','self.number < self.last'),
('misspelled key of a map from another file','src/web/pages_office.yus','look.amount(v["tax"])','look.amount(v["taxes"])'),
('a comparison the wrong way round','src/sales/invoices.yus','if amount <= 0 or amount > left','if amount <= 0 or amount < left'),
('the same method twice in a class','src/core/paging.yus','    fn has_previous()','    fn last() -> int { return 1 }\n    fn has_previous()'),
('a parameter is changed','src/people/audit.yus','fn recent(limit: int = 100, offset: int = 0) -> list[any] {','fn recent(limit: int = 100, offset: int = 0) -> list[any] {\n    limit = 5\n   '),
('an argument missing in a call of an own method','src/core/form.yus','"is not an e-mail address", needed)','needed)'),
('a private function of another file','src/people/users.yus','db.count("users", {"role"','db._target("users", {"role"'),
('a name from inside a block used after it','src/core/form.yus','for name, text in self.errors { parts.add(name + " " + text) }','for name, text in self.errors { let one = name + " " + text }\n        parts.add(one)'),
('misspelled function of the library','src/core/money.yus','if not regex.whole(','if not regex.wholly('),
# crypto.token_hex() stood here first; that call is allowed, so it was no mistake
('an argument missing for the library','src/core/days.yus','regex.whole("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", text)','regex.whole("^[0-9]{4}-[0-9]{2}-[0-9]{2}$")'),
('list + text','src/core/sheet.yus','    return csv.encode(lines)','    lines += "end"\n    return csv.encode(lines)'),
('the wrong name in a formatted text','src/purchases/purchases.yus','f"$waiting pieces are still','f"$wating pieces are still'),
]
only=[a for a in sys.argv[1:] if a[0]!='-']; fast='--check' in sys.argv
if '--second' in sys.argv: M=SECOND
tests=[p.stem for p in (R/'tests').glob('test_*.yus') if p.stem not in('test_people','test_web')]+['test_people','test_web']
rows=[]
for k,(name,file,old,new) in enumerate(M,1):
    if only and str(k) not in only: continue
    shutil.rmtree(W,ignore_errors=True); shutil.copytree(R,W)
    p=W/file; s=p.read_text(); s=s.replace('import "data/db.yus" as db','import "data/db.yus" as db\nimport "core/money.yus" as money',1) if 'money.share(p[4]' in new else s; assert s.count(old)>=1,(name,'is not there any more'); p.write_text(s.replace(old,new,1))
    found=''
    for f in sorted((W/'src').rglob('*.yus')):
        r=subprocess.run([T+'yumiscript-edit','check',str(f)],capture_output=True,text=True)
        if r.returncode or r.stdout: found=(r.stdout+r.stderr).split('\n')[0].split('large/')[-1]; 
        if found and f==p: break
    if fast: print(f'{k}|{name}|check: {found[:170]}',flush=True); continue
    r=subprocess.run([T+'yumiscript','lint',str(p)],capture_output=True,text=True,env=env); note=r.stderr.strip().split('\n')[0].split('large/')[-1]
    b=subprocess.run([T+'yumic','build','src/main.yus','-o',Q+'/sm','--profile=v3'],capture_output=True,text=True,cwd=W,env=env); build=(b.stdout+b.stderr).strip().split('\n')[0] if b.returncode else ''
    t=''
    if not found and not build:
        for x in tests:
            b=subprocess.run([T+'yumic','build',f'tests/{x}.yus','-o',Q+'/st','--profile=v3'],capture_output=True,text=True,cwd=W,env=env)
            if b.returncode: t=x+': '+(b.stdout+b.stderr).strip().split('\n')[0]; break
            r=subprocess.run([Q+'/st'],capture_output=True,text=True,cwd=W,env=env,timeout=100)
            if r.returncode: t=x+': '+[l for l in r.stderr.strip().split('\n') if not l.startswith('{')][0]; break
    print(f'{k}|{name}|check: {found[:150]}|note: {note[:100]}|build: {build[:130]}|tests: {t[:170]}',flush=True)
shutil.rmtree(Q,ignore_errors=True)
