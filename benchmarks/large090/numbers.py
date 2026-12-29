def run(n,rounds):
    x=[0]*n
    for i in range(n): x[i]=(i*7919)%1000003
    s=0
    for r in range(rounds):
        for i in range(1,n): x[i]=(x[i]+x[i-1]+r)%1000003
        for v in x: s+=v
    print(s)
run(10000000,5)
