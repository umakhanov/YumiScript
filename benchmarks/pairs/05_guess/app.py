# Guess the number from 1 to 100.  For a test the secret can be given as an argument.
import random
import sys

secret = int(sys.argv[1]) if len(sys.argv) > 1 else random.randint(1, 100)
tries = 0
guess = None
while guess != secret:
    guess = int(input("Your guess: "))
    tries += 1
    if guess < secret:
        print("Too low")
    elif guess > secret:
        print("Too high")
print(f"Right! Tries: {tries}")
