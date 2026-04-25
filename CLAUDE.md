# Voice Agent — Claude Code Guidelines

## Git Commit Rules

- Commit messages must be written in English
- Format: `<type>: <description>`, type is one of feat / fix / refactor / docs / test / chore
- **Never mention any AI/language model names in commit messages** (including but not limited to GPT, Claude, Gemini, Qwen, LLaMA, Moshi, Ultravox, Whisper, etc.)
- Never add Co-Authored-By or any AI tool attribution in commit messages
- Commit once per completed section in tasks.md, not per individual task

## Project Structure

- `backend/` — FastAPI WebSocket server, Provider Adapter, Silero VAD
- `frontend/` — React + Vite voice conversation UI
- `openspec/` — Spec documents (proposal, specs, design, tasks)
- `docker-compose.yml` — All services including backend and local model server

## Development

- All backend development happens inside Docker (volume mount + uvicorn --reload)
- Never use venv or conda for backend — Docker is the only environment
- Local model inference server runs via Docker Compose
- Environment variables go in `.env`, reference `.env.example`, never commit `.env`
- Model weight files (`.safetensors`, `.bin`, `.gguf`) are excluded from version control

## Implementation Order

Follow sections in `openspec/changes/voice-conversation-app/tasks.md` in order. Commit after each completed section before moving to the next.
