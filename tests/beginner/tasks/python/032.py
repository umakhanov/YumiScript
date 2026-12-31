from collections import Counter

for letter, count in Counter("hello").items():
    print(letter, count)
