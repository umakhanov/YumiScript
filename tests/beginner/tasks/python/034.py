address = "annette@b.co"
valid = address.count("@") == 1 and "." in address.split("@")[1]
print("yes" if valid else "no")
