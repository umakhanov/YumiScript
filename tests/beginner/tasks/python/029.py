text = "Never odd or even"
letters = text.lower().replace(" ", "")
print("yes" if letters == letters[::-1] else "no")
