# Settings from app.ini; the variables APP_HOST, APP_PORT and APP_DEBUG win over the file; wrong values are refused.
import os
import sys
from configparser import ConfigParser

from pydantic import BaseModel, Field, ValidationError


class Settings(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    debug: bool = False


file = ConfigParser()
file.read("app.ini", encoding="utf-8")
values = dict(file["app"])
for name in Settings.model_fields:
    if (value := os.environ.get(f"APP_{name.upper()}")) is not None:
        values[name] = value
try:
    settings = Settings(**values)
except ValidationError as problem:
    print("wrong setting:", problem.errors()[0]["loc"][0])
    sys.exit(1)
print(f"{settings.host}:{settings.port} debug {'on' if settings.debug else 'off'}")
