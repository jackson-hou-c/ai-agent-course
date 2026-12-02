# Literal 限定固定值
from typing import Literal,Eunm


ModelName = Literal["deepseek-chat", "qwen-plus", "gpt-4o-mini"]

def chat(message:str,model:ModelName):
    return f"使用 {model} 回答：{message}"


print(chat("什么是 AI Agent？", "deepseek-chat"))