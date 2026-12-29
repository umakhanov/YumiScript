def run():
    k=0;x=3**40000;y=7**30000
    for i in range(60): k+=x*y%1000000007
    print(k)
run()
