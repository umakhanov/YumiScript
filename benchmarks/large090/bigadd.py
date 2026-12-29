def run():
    a=0;b=1
    for i in range(100000):
        t=a+b; a=b; b=t
    print(a%1000000007)
run()
