def run():
    k=0;x=3**8000
    for i in range(200):
        t=str(x+i); k+=len(t)+int(t)%10
    print(k)
run()
