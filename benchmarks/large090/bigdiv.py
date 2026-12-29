def run():
    x=3**40000;y=7**10000+1;k=0
    for i in range(60): k+=(x+i)%y%1000
    print(k)
run()
