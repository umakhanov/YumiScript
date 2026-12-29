#include <cstdio>
#include <vector>
using M=std::vector<std::vector<double>>;
static M make(int n,int k){M m; for(int i=0;i<n;i++){std::vector<double> r; for(int j=0;j<n;j++) r.push_back((i*k+j)%10+0.5); m.push_back(r);} return m;}
static M times(const M&a,const M&b,int n){M c; for(int i=0;i<n;i++){std::vector<double> r; for(int j=0;j<n;j++){double s=0; for(int k=0;k<n;k++) s+=a[i][k]*b[k][j]; r.push_back(s);} c.push_back(r);} return c;}
int main(){int n=200; M c=times(make(n,3),make(n,7),n); printf("%lld %lld\n",(long long)(c[3][5]*1000),(long long)(c[n-1][n-1]*1000));}
