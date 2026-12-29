#include <cstdio>
#include <vector>
int main(){const long n=10000000;std::vector<long> x(n);for(long i=0;i<n;i++)x[i]=(i*7919)%1000003;long s=0;for(long r=0;r<5;r++){for(long i=1;i<n;i++)x[i]=(x[i]+x[i-1]+r)%1000003;for(long v:x)s+=v;}printf("%ld\n",s);}
