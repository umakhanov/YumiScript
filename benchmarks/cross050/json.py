import json
def make_doc():
    parts = []
    for i in range(30000):
        parts.append('{"id":' + str(i) + ',"v":' + str(i % 1000) + ',"tag":"t' + str(i) + '"}')
    return "[" + ",".join(parts) + "]"
def run():
    doc = make_doc()
    total = 0
    for rep in range(3):
        items = json.loads(doc)
        for it in items:
            total += it["v"]
    print(len(doc), total)
run()
