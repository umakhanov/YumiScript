#include <cstdio>
#include <vector>
int main(){ int n=100000; std::vector<long long> xs; for(int i=0;i<n;i++)xs.push_back(i%1000); long long s=0; for(int r=0;r<100;r++){ for(int i=1;i<n;i++) xs[i]=(xs[i]+xs[i-1]+r)%1000; for(long long x:xs) s+=x;} printf("%lld\n",s); }
