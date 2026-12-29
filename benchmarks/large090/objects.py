class P:
    __slots__=("x","y","n")
    def __init__(s,x,y,n): s.x=x;s.y=y;s.n=n
    def move(s,dx,dy): s.x+=dx;s.y+=dy;s.n+=1
def run(c,rounds):
    v=[P(i,i*2,0) for i in range(c)]; s=0
    for r in range(rounds):
        for p in v:
            p.move(1,r); s+=p.x-p.y
    print(s,v[7].n)
run(200000,50)
