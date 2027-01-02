people = {"Ann": 30, "Bob": 25, "Eve": 41}
print(*sorted(people, key=people.get))
