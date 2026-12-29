# A service of its own in front of a model: POST /ask {"question": text} with a token, the answer as server-sent events.
# Environment: OPENAI_BASE_URL, OPENAI_API_KEY, SERVICE_TOKEN, PORT.
import json
import os
import secrets
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

model = AsyncOpenAI(max_retries=0)
app = FastAPI()
bearer = HTTPBearer(auto_error=False)


def signed_in(given: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if given is None or not secrets.compare_digest(given.credentials.encode(), os.environ["SERVICE_TOKEN"].encode()):
        raise HTTPException(401)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


async def answer(question):
    messages = [{"role": "user", "content": question}]
    async for chunk in await model.chat.completions.create(model="demo-model", messages=messages, stream=True):
        if chunk.choices and chunk.choices[0].delta.content:
            yield "data: " + json.dumps({"text": chunk.choices[0].delta.content}, ensure_ascii=False) + "\n\n"
    yield "data: [DONE]\n\n"


@app.post("/ask", dependencies=[Depends(signed_in)])
async def ask(body: Question):
    return StreamingResponse(answer(body.question), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


uvicorn.run(app, port=int(os.environ["PORT"]), log_level="warning")
