from string import ascii_lowercase as letters

table = str.maketrans(letters, letters[3:] + letters[:3])
print("abc xyz".translate(table))
