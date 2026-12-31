from collections import Counter

words = "to be or not to be".split()
for word, count in Counter(words).most_common(2):
    print(word, count)
