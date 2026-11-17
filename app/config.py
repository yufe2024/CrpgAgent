import os
from dataclasses import dataclass

@dataclass
class Settings:
    api_key:str
    base_url:str
    model:str
    timeout:float
    thinking:str

    @classmethod
    def from_environment(cls):
        api_key=(
            os.getenv("LLM_API_KEY")
            or os.getenv("DEEPSEEK_API_KEY")
        )

        if not api_key:
            raise ValueError("没有key")

        return cls(
            api_key=api_key,
            base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
            model=os.getenv("LLM_MODEL", "deepseek-flash"),
            timeout=float(os.getenv("LLM_TIMEOUT", "25")),
            thinking=os.getenv("LLM_THINKING", "disabled"),
        )