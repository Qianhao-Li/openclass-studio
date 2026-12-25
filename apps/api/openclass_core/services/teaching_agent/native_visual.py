from pydantic import Field

from .workspace import Input


class NodeContent(Input):
    prompt: str = Field(default="", max_length=4000)
    answer: str = Field(default="", max_length=16000)
    markdown: str = ""
