class Account:
    def __init__(self):
        self.balance = 0

    def put(self, amount):
        self.balance += amount

    def take(self, amount):
        if amount > self.balance:
            print("not enough")
        else:
            self.balance -= amount


account = Account()
account.put(100)
account.take(30)
account.take(100)
print(account.balance)
