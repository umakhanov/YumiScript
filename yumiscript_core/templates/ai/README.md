# YumiScript ai

## Quick start (5 lines)

1. `yumiscript init mychat --template ai`, then `cd mychat`.
2. `yumiscript test` runs the test of the template (no network needed); it must end with `1/1 passed`.
3. Choose a service: `export AI_PROVIDER=ollama AI_MODEL=your-model` (or `llamacpp`, `openai`, `anthropic`, `gemini`; the key goes into `AI_TOKEN`).
4. `yumiscript run`, then type a message; `/quit` ends the conversation.
5. Step 4 needs a service that answers at that address; steps 1 and 2 need nothing.

Run with `yumiscript run` and test with `yumiscript test`.
The answer appears while it is written. Settings are read from the environment only; never write a key into a file of the project:

- `AI_PROVIDER`: `ollama`, `llamacpp`, `openai`, `anthropic` or `gemini`. For any other OpenAI-compatible service give its address instead: `AI_BASE_URL=http://127.0.0.1:8001/v1`.
- `AI_MODEL`: the name of the model.
- `AI_TOKEN`: the key. Without it a named provider uses its usual variable (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`).

Tools, structured answers, pictures, sound and embeddings: `docs/GUIDE_AI_EN.md` and `docs/GUIDE_AI_RU.md` of YumiScript.
