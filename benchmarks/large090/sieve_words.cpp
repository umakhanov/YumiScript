#include <cstdio>
#include <vector>
int main(){const long n=20000000;std::vector<long> f(n+1,4);for(long i=2;i*i<=n;i++)if(f[i]==4)for(long j=i*i;j<=n;j+=i)f[j]=2;long c=0;for(long m=2;m<=n;m++)c+=f[m]==4;printf("%ld\n",c);}
