kind = "stop"
match kind:
    case "start":
        print("Go")
    case "stop":
        print("Halt")
    case _:
        print("What?")
