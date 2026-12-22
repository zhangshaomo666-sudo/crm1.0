from pydantic import BaseModel, ConfigDict, Field, model_validator


class CustomerAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    owner_id: str | None = Field(default=None, min_length=1, max_length=36)
    collaborator_ids: list[str] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("至少提供负责人或协作人列表")
        if "owner_id" in self.model_fields_set and self.owner_id is None:
            raise ValueError("负责人不能为空")
        if "collaborator_ids" in self.model_fields_set:
            if self.collaborator_ids is None:
                raise ValueError("协作人列表不能为 null，清空请传 []")
            if any(not value.strip() or len(value) > 36 for value in self.collaborator_ids):
                raise ValueError("无效协作人 ID")
            if len(self.collaborator_ids) != len(set(self.collaborator_ids)):
                raise ValueError("协作人不能重复")
        return self
