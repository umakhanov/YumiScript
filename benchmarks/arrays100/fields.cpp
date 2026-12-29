#include <cstdio>
struct B{double x,y,vx,vy,m;};
int main(){B a{0,0,0,0.1,1},b{1,0,0,-0.1,0.5};for(int i=0;i<1000000;i++){double dx=b.x-a.x,dy=b.y-a.y,d=dx*dx+dy*dy+0.01,k=0.0001/d;a.vx=a.vx+dx*k*b.m;a.vy=a.vy+dy*k*b.m;b.vx=b.vx-dx*k*a.m;b.vy=b.vy-dy*k*a.m;a.x=a.x+a.vx*0.001;a.y=a.y+a.vy*0.001;b.x=b.x+b.vx*0.001;b.y=b.y+b.vy*0.001;}printf("%lld %lld\n",(long long)(a.x*1000000),(long long)(b.y*1000000));}
