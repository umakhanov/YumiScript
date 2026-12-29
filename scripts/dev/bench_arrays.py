"""bench_arrays.py [COMPILER]: benchmarks/arrays100 in YumiScript, C++ and Python, the best of five runs"""
import os, subprocess, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRATCH = os.environ.get("YUMI_SCRATCH", os.path.join(tempfile.gettempdir(), "yumiscript-dev"))
CXX = os.environ.get("CXX", "g++")
A=ROOT+"/benchmarks/arrays100"; B=SCRATCH+"/arrays"; os.makedirs(B,exist_ok=True); comp=sys.argv[1] if len(sys.argv)>1 else ROOT+"/bootstrap/yumic-seed"
def t(c,n=5):
    b=9;o=None
    for _ in range(n):
        s=time.perf_counter();p=subprocess.run(c,capture_output=True,text=True);b=min(b,time.perf_counter()-s);o=(p.stdout+p.stderr).strip()
    return b,o
for n in sorted(f[:-4] for f in os.listdir(A) if f.endswith(".yus")):
    if not os.path.exists(f"{B}/{n}.c.bin"): subprocess.run([CXX,"-O2","-o",f"{B}/{n}.c.bin",f"{A}/{n}.cpp"],check=True)
    subprocess.run([comp,"build",f"{A}/{n}.yus","-o",f"{B}/{n}.m.bin","--profile=v3"],check=True)
    m,o=t([f"{B}/{n}.m.bin"]); c,o2=t([f"{B}/{n}.c.bin"]); p,o3=t([sys.executable,f"{A}/{n}.py"],1)
    print("%-8s yumiscript %.4f c++ %.4f python %.4f  m/c++ %.1f py/m %.1f %s"%(n,m,c,p,m/c,p/m,"same" if o==o2==o3 else (o,o2,o3)))
