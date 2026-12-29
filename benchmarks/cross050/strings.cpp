#include <cstdio>
#include <string>

static std::string build() {
    std::string s;
    for (int i = 0; i < 200000; i++) s += static_cast<char>(97 + i % 26);
    return s;
}

// replace every non-overlapping occurrence of `from` by `to`, scanning left to right
static std::string replace_all(const std::string &s, const std::string &from, const std::string &to) {
    std::string out;
    std::size_t i = 0;
    while (true) {
        std::size_t j = s.find(from, i);
        if (j == std::string::npos) {
            out.append(s, i, std::string::npos);
            return out;
        }
        out.append(s, i, j - i);
        out += to;
        i = j + from.size();
    }
}

static long long checksum(const std::string &s) {
    long long h = 7;
    for (unsigned char c : s) h = (h * 31 + c) % 1000000007LL;
    return h;
}

static void run() {
    long long total = 0;
    std::size_t n = 0;
    for (int rep = 0; rep < 5; rep++) {
        std::string s = build();
        s = replace_all(s, "abc", "X");
        s = replace_all(s, "mno", "__");
        total = (total + checksum(s)) % 1000000007LL;
        n = s.size();
    }
    std::printf("%zu %lld\n", n, total);
}

int main() {
    run();
    return 0;
}
