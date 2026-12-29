# A store of passwords in vault.bin, encrypted with the password in VAULT_PASSWORD: set NAME SECRET, get NAME, list.
import json
import os
import sys
from base64 import urlsafe_b64encode
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

VAULT = Path("vault.bin")


def cipher(salt):
    kdf = Scrypt(salt=salt, length=32, n=2**17, r=8, p=1)
    return Fernet(urlsafe_b64encode(kdf.derive(os.environ["VAULT_PASSWORD"].encode())))


def load():
    if not VAULT.exists():
        return {}
    data = VAULT.read_bytes()
    try:
        return json.loads(cipher(data[:16]).decrypt(data[16:]))
    except InvalidToken:
        sys.exit("error: wrong password")


def save(secrets):
    salt = os.urandom(16)
    VAULT.write_bytes(salt + cipher(salt).encrypt(json.dumps(secrets).encode()))


secrets = load()
match sys.argv[1:]:
    case ["set", name, secret]:
        secrets[name] = secret
        save(secrets)
    case ["get", name]:
        print(secrets[name] if name in secrets else sys.exit(f"error: no entry {name}"))
    case _:
        print(*sorted(secrets), sep="\n")
