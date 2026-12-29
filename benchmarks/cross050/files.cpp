#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>

static void run() {
    const char *path = "/tmp/cross050_files.dat";
    std::string text;
    for (int i = 0; i < 100000; i++) text += "row " + std::to_string(i) + " abcdefghijklmnopqrstuvwxyz0123456789ABCD\n";
    {
        std::ofstream out(path, std::ios::binary);
        out.write(text.data(), static_cast<std::streamsize>(text.size()));
    }
    std::ifstream in(path, std::ios::binary);
    std::string back((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    std::size_t lines = 1;
    for (char c : back)
        if (c == '\n') lines++;
    std::printf("%zu %zu %s\n", back.size(), lines, back == text ? "true" : "false");
}

int main() {
    run();
    return 0;
}
