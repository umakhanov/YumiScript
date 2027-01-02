from hashlib import sha256

print(sha256(b"abc").hexdigest()[:8])
