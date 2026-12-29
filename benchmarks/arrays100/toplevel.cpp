#include <cstdio>
int main(){double s=0,x=1;for(int i=0;i<3000000;i++){x=x*1.0000001+0.000001;s=s+x/3.0;}printf("%lld\n",(long long)s);}
