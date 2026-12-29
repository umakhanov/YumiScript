#include <cstdio>
#include <vector>
struct P{long x,y,n;__attribute__((noinline)) void move(long dx,long dy){x+=dx;y+=dy;n++;}};
int main(){std::vector<P*> v;for(long i=0;i<200000;i++)v.push_back(new P{i,i*2,0});long s=0;for(long r=0;r<50;r++)for(P*p:v){p->move(1,r);s+=p->x-p->y;}printf("%ld %ld\n",s,v[7]->n);}
