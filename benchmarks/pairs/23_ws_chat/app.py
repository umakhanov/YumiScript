# A chat over WebSocket: ws://HOST/chat/NAME; what one writes everybody gets.
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

app = FastAPI()
room: set[WebSocket] = set()


async def broadcast(text: str):
    for socket in list(room):
        await socket.send_text(text)


@app.websocket("/chat/{name}")
async def chat(socket: WebSocket, name: str):
    await socket.accept()
    room.add(socket)
    await broadcast(f"{name} is here")
    try:
        while True:
            text = await socket.receive_text()
            await broadcast(f"{name}: {text}")
    except WebSocketDisconnect:
        room.remove(socket)
        await broadcast(f"{name} has left")


uvicorn.run(app, port=8000)
