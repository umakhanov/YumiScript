def run():
    s=1;m=2**1279-1
    for i in range(20000): s=s*s%m+3
    print(s%1000007)
run()
