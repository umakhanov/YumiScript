#include <cstdio>
#include <vector>
int main(){ int n=100000; std::vector<double> xs,ys; for(int i=0;i<n;i++){xs.push_back(i*0.5);ys.push_back(1.0/(i+1));} double s=0; for(int r=0;r<100;r++) for(int i=0;i<n;i++){ s=s+xs[i]*ys[i]; xs[i]=xs[i]*0.99+0.25;} printf("%lld\n",(long long)(s*1000)); }
