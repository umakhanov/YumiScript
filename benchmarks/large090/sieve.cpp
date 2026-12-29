#include <cstdio>
#include <vector>
int main(){const int n=20000000;std::vector<bool> f(n+1,true);for(int i=2;(long)i*i<=n;i++)if(f[i])for(int j=i*i;j<=n;j+=i)f[j]=false;int c=0;for(int m=2;m<=n;m++)c+=f[m];printf("%d\n",c);}
