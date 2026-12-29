def run(n):
    f=[True]*(n+1); i=2
    while i*i<=n:
        if f[i]:
            j=i*i
            while j<=n:
                f[j]=False; j+=i
        i+=1
    c=0
    for m in range(2,n+1):
        if f[m]: c+=1
    return c
print(run(20000000))
