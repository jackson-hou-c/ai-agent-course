from pydantic import BaseModel


class ChatResponse(BaseModel):
    answer: str
    session_id: str | None = None
    trace_id: str | None = None


response = ChatResponse(answer="你好，我是 AI 助手")

print(response.model_dump(exclude={"trace_id"}))
print(response.model_dump(include={"answer"}))

print(response.model_dump(exclude_none=True))