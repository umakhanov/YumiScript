from collections import defaultdict

groups = defaultdict(list)
for word in ["apple", "avocado", "banana", "cherry"]:
    groups[word[0]].append(word)
for letter, words in groups.items():
    print(f"{letter}:", *words)
