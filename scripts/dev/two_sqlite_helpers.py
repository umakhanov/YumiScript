"""SQLite helpers and the sqlite3 of Python on the same random requests: values, errors, scripts, transactions.  two_sqlite_helpers.py SEED ROUNDS HELPER HELPER|python
A helper can be a command with arguments: "wine_run.sh yhp-sqlite-lib.exe"."""
import random, shlex, sqlite3, subprocess, sys, os
seed, count, A, B = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4]
R = random.Random(seed)
def esc(s): return s.replace("\\","\\\\").replace("\t","\\t").replace("\n","\\n").replace("\r","\\r").replace("\0","\\0")
def text():
    return "".join(R.choice(["a","B","щ","😀","\\","\t","\n","\r","'",'"',";","--","/*","?",":x","\0"," ","0","NULL","%"]) for _ in range(R.choice([0,1,3,10,60])))
def value():
    k=R.randrange(9)
    if k==0: return "n"
    if k<3: return "i%d"%R.choice([0,1,-1,2**63-1,-2**63,R.randrange(-10**6,10**6),2**53+1])
    if k<5: return "f"+repr(R.choice([0.0,-0.0,1.5,0.1,1e300,5e-324,R.random(),R.random()*10.0**R.randrange(-300,300),float("inf"),float("-inf"),1e15,1e16]))
    if k<8: return "t"+text()
    return "x"+bytes(R.randrange(256) for _ in range(R.choice([0,1,5,40]))).hex()
COLS="a,b,c,d,u"
def request():
    k=R.randrange(22); v=[value() for _ in range(5)]
    if k<7: return ("exec","insert into t(a,b,c,d,u) values(?,?,?,?,?)",v)
    if k==7: return ("exec","insert or replace into t(id,a,u) values(?,?,?)",["i%d"%R.randrange(30)]+v[:2])
    if k==8: return ("exec","update t set b=?, n=n+1 where a=?",v[:2])
    if k==9: return ("exec","delete from t where id=?",["i%d"%R.randrange(60)])
    if k<13: return ("query",R.choice(["select * from t order by id desc limit 7","select id, typeof(a), a, length(b), hex(c) from t where a>? order by id","select count(*) as n, sum(b), max(a) from t","select ?1 as x, ?2 as \"y y\", ?1 || ?2 as z","select a, a, b as a from t limit 3","with q as (select ? as v) select v, v is null from q","values(?,?),(3,4)","select * from t where 0"]),v[:R.randrange(3)])
    if k==13: return ("exec","insert into v(x) values(?)",v[:1])
    if k==14: return ("exec","insert into w(x,y) values(?,?)",v[:2])
    if k==15: return ("script",R.choice(["begin","commit","rollback","savepoint s","release s","rollback to s","insert into w values(1,2); insert into w values(1,3)","-- nothing","insert into t(a) values('x;y'); delete from w;","create table if not exists z(q); drop table z"]),None)
    if k==16: return ("query",R.choice(["selec 1","select nope from t","select * from nope","select 'abc","select 1 +","select \"","insert into t(a) values(1) returning id, a","pragma user_version","explain query plan select 1","select abs(-9223372036854775807-1)","select json_extract('{',1)","select 1; ","/* x */ select 2 -- end",""," ;"]),[])
    if k==17: return ("exec",R.choice(["insert into t(nope) values(1)","insert into t(a) values(1,2)","create table t(x)","drop table nope","insert into v(x) values(null)","insert into w(x,y) values(5,-1)","insert into f(p) values(9999)","create index if not exists i on t(b)","pragma user_version=5"]),[])
    if k==18: return ("exec","insert into v(x) values(?)",v[:3])
    return ("query","select id,a,b,c,d,u,n from t where id in (?,?,?)",["i%d"%R.randrange(60) for _ in range(3)])
class H:
    def __init__(s,p): s.p=subprocess.Popen(shlex.split(p),stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=dict(os.environ)); s.p.stdout.readline(); s.i=0
    def ask(s,verb,args):
        s.i+=1; s.p.stdin.write(("\t".join([str(s.i),verb]+[esc(a) for a in args])+"\n").encode()); s.p.stdin.flush(); out=[]
        while True:
            l=s.p.stdout.readline().decode()
            if not l: return out+["ENDED"]
            f=l.rstrip("\n").split("\t")[1:]; 
            if f[0]=="row": f=["row"]+[("f%r"%float(c[1:]) if c[0]=="f" else c) for c in f[1:]]
            out.append("\t".join(f))
            if f[0] in("ok","err"): return out
class Python:
    """the same answers from the module sqlite3: which errors, which values, in the words of the helpers"""
    def __init__(s,p): s.db=None
    def ask(s,verb,args):
        if verb=="open": s.db=sqlite3.connect(args[0],isolation_level=None); return ["ok"]
        if verb=="close": s.db.close(); return ["ok"]
        def give(v): return {"n":lambda x:None,"i":int,"f":float,"t":str,"x":bytes.fromhex}[v[0]](v[1:])
        def take(v): return "n" if v is None else "i%d"%v if isinstance(v,int) else "f%r"%v if isinstance(v,float) else "t"+esc(v) if isinstance(v,str) else "x"+v.hex()
        try:
            if not args[0].strip(" ;\n") or args[0].startswith("--"): return {"query":["ok\t0"],"exec":["ok\t0\t0"],"script":["ok"]}[verb]      # the module gives the error of the statement before it
            if "\0" in args[0]: raise sqlite3.Error("the query contains a null character")
            if verb=="script":
                # executescript of Python ends an open transaction first, sqlite3_exec does not: one statement after the other
                part=""
                for sign in args[0]+";":
                    part+=sign
                    if sign==";" and sqlite3.complete_statement(part): s.db.execute(part); part=""
                if part.strip(" ;\n"): s.db.execute(part)
                return ["ok"]
            c=s.db.execute(args[0],[give(v) for v in args[1:]]); out=[]
            if verb=="query":
                out=["\t".join(["cols"]+[esc(d[0]) for d in c.description or []])]
                rows=c.fetchall(); return out+["\t".join(["row"]+[take(v) for v in r]) for r in rows]+["ok\t%d"%len(rows)]
            c.fetchall()
            return ["ok\t%d\t%d"%s.db.execute("select changes(), last_insert_rowid()").fetchone()]
        except sqlite3.Error as e: return ["err\t%s\t%s"%(getattr(e,"sqlite_errorcode",1),esc(str(e).split(" with text ")[0]))]
SET="create table t(id integer primary key,a,b,c,d,u unique,n int default 0);create table v(x text not null check(length(x)<20));create table w(x int primary key,y int check(y>0)) without rowid;create table f(p references t(id));pragma foreign_keys=on;"
bad={}; total=0
for round in range(count):
    hs=[Python(p) if p=="python" else H(p) for p in (A,B)]
    for h in hs: h.ask("open",[":memory:"]); h.ask("script",[SET])
    for _ in range(60):
        verb,sql,vals=request(); args=[sql]+(vals or [])
        r=[h.ask(verb,args) for h in hs]; total+=1
        # Python counts the values itself, the helpers leave that to std.database
        if "Incorrect number of bindings" in r[1][-1]: continue
        # a statement without columns: with an empty line of names or without one
        r=[[l for l in x if l!="cols"] for x in r]
        if r[0]!=r[1]:
            key=(verb,sql[:40],r[0][-1][:50],r[1][-1][:50]); 
            if key not in bad: bad[key]=(args,r)
    for h in hs:
        h.ask("close",[])
        if isinstance(h,H): h.p.wait()
print(total,"requests",len(bad),"kinds of difference")
for k,(a,r) in list(bad.items())[:25]: print("---",repr(a)[:200]); print("  one  ",repr(r[0])[:260]); print("  other",repr(r[1])[:260])
