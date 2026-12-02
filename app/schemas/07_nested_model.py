from pydantic import BaseModel, Field,ValidationError,ConfigDict


class Message(BaseModel):
    role: str = Field(..., description="消息角色")
    content: str = Field(..., min_length=1, description="消息内容")


class ChatRequest(BaseModel):
    # ConfigDict：允许用字段名和别名同时赋值
    # extra='forbid'：禁止多余字段
    model_config = ConfigDict(populate_by_name=True,extra="forbid")


    messages: list[Message] = Field(..., description="对话消息列表")
    model: str = Field(default="deepseek-chat", description="模型名称")
    session_id:int = Field(default=1,alias="sessionID")


request = ChatRequest(
    messages=[
        Message(role="system", content="你是一个专业的 AI 助手"),
        Message(role="user", content="什么是 RAG？")
    ]
)

print(request.model_dump())
try:
    request =  ChatRequest(messages=[
        {
            "role": "user",
            "content": "RAG"
        }
    ],
    sessionID="1222",
    un_konw_word="111")
except ValidationError as e:
    print(e)

# print(request.model_dump(by_alias=True))
print(request.model_dump())
