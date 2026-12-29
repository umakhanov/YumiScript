import sys
with open(sys.argv[1] + "/book.txt", encoding="utf-8") as f:
    text = f.read()
out = text.replace("river", "ocean").replace("мир", "свет")
at = text.find("nothing here")
print(text.count("river"), out.count("ocean"), "null" if at < 0 else at, str("garden" in text).lower(), len(out), len(text.lower()), len(text.split(" ")))
with open(sys.argv[2], "w", encoding="utf-8") as f:
    f.write(out)
