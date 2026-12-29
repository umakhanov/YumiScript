#include <cstdio>
__attribute__((noinline)) static double f(double x,double y){return x*x*0.5+y/(x+1.5);}
int main(){double s=0;for(long long i=0;i<5000000;i++)s=s+f(i*0.001,s)*0.0001;printf("%lld\n",(long long)s);}
