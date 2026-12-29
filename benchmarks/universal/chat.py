# A model behind an OpenAI-compatible address: an answer shown while it arrives, a function the model may call, a checked structured answer.
# Arguments: address, key.
import json
import sys

from openai import OpenAI
from pydantic import BaseModel


class City(BaseModel):
    name: str
    population: int


def add(a, b):
    return a + b


client = OpenAI(base_url=sys.argv[1], api_key=sys.argv[2], max_retries=0)
stream = client.chat.completions.create(model="demo-model", messages=[{"role": "user", "content": "Say something short"}], stream=True)
for chunk in stream:
    if chunk.choices and chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)
print()
functions = {"add": add}
number = {"type": "integer"}
schema = {"type": "object", "properties": {"a": number, "b": number}, "required": ["a", "b"], "additionalProperties": False}
tools = [{"type": "function", "function": {"name": "add", "description": "Adds two numbers", "parameters": schema}}]
messages = [{"role": "user", "content": 'use add {"a": 2, "b": 3}'}]
for _ in range(10):
    reply = client.chat.completions.create(model="demo-model", messages=messages, tools=tools).choices[0].message
    if not reply.tool_calls:
        break
    messages.append({"role": "assistant", "content": reply.content, "tool_calls": [c.model_dump() for c in reply.tool_calls]})
    for request in reply.tool_calls:
        try:
            result = json.dumps(functions[request.function.name](**json.loads(request.function.arguments)))
        except Exception as problem:
            result = "error: " + str(problem)
        messages.append({"role": "tool", "tool_call_id": request.id, "content": result})
else:
    raise RuntimeError("too many steps")
print(reply.content)
messages = [{"role": "user", "content": "Name a city"}]
city = client.chat.completions.parse(model="demo-model", messages=messages, response_format=City).choices[0].message.parsed
print("<" + city.name + ">", city.population)
