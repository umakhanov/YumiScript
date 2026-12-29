def run():
    h=1;n=0
    for i in range(1000000):
        h=(h*1099511628211+i)%18446744073709551616
        if h%2==1: n+=1
    print(h,n)
run()
