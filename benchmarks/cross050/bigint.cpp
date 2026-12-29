// No big-integer type in the C++ standard library: a hand-written base-10^9 limb vector (multiply by a small int).
#include <cstdio>
#include <string>
#include <vector>

static std::vector<unsigned int> fact(unsigned long long n) {
    std::vector<unsigned int> limbs{1};
    for (unsigned long long i = 2; i <= n; i++) {
        unsigned long long carry = 0;
        for (auto &l : limbs) {
            unsigned long long v = static_cast<unsigned long long>(l) * i + carry;
            l = static_cast<unsigned int>(v % 1000000000ULL);
            carry = v / 1000000000ULL;
        }
        while (carry > 0) {
            limbs.push_back(static_cast<unsigned int>(carry % 1000000000ULL));
            carry /= 1000000000ULL;
        }
    }
    return limbs;
}

static std::string to_string(const std::vector<unsigned int> &limbs) {
    std::string s = std::to_string(limbs.back());
    char buf[16];
    for (std::size_t k = limbs.size() - 1; k-- > 0;) {
        std::snprintf(buf, sizeof buf, "%09u", limbs[k]);
        s += buf;
    }
    return s;
}

static void run() {
    std::string s;
    for (int rep = 0; rep < 20; rep++) s = to_string(fact(1000));
    int digit_sum = 0;
    for (char c : s) digit_sum += c - 48;
    std::printf("%zu %d %s %s\n", s.size(), digit_sum, s.substr(0, 5).c_str(), s.substr(s.size() - 5).c_str());
}

int main() {
    run();
    return 0;
}
