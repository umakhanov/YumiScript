# A conversation with a model in the terminal; the answer appears while it is written.  "quit" ends it.
from openai import OpenAI

client = OpenAI()
history = [{"role": "system", "content": "Be brief"}]
while (question := input("You: ")) != "quit":
    history.append({"role": "user", "content": question})
    answer = ""
    stream = client.chat.completions.create(
        model="gpt-4o-mini", messages=history, stream=True
    )
    for chunk in stream:
        if chunk.choices and (piece := chunk.choices[0].delta.content):
            print(piece, end="", flush=True)
            answer += piece
    print()
    history.append({"role": "assistant", "content": answer})
