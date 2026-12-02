from pydantic import BaseModel, Field, ValidationError, field_validator,model_validator


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    email:str
    stream: bool = True
    callback_url: str | None = None
    
    # field_validator：字段级校验
    # @field_validator("message")
    # @classmethod
    # def validate_message(cls, value: str) -> str:
    #     if "广告" in value:
    #         raise ValueError("message 不能包含广告内容")

    #     return value

    # @field_validator("email")
    # @classmethod
    # def normalize_email(cls, value: str) -> str:
    #     return value.strip().lower()


    # 字段校验适合检查单个字段。
    # 但是有些规则涉及多个字段。
    @model_validator(mode="after")
    def validate_callback_url(self):
        if self.stream is False and self.callback_url is None:
            raise ValueError("非流式任务必须提供 callback_url")

        return self


try:
    request = ChatRequest(message="这是一条广告",email="  DAWEI@EXAMPLE.COM  ",stream=False)
except ValidationError as e:
    print(e)

# print(request)
# result = ChatRequest(message="这是一条广告",email="  DAWEI@EXAMPLE.COM  ")
# print(result)





