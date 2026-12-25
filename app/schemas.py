from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

Status = Literal["new", "in_progress", "waiting", "resolved", "closed"]
Priority = Literal["low", "normal", "high", "critical"]
class IssueCreate(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    ticket_type: Literal["incident", "service_request"] = "incident"
    category: str = Field(default="Other", min_length=2, max_length=40)
    priority: Priority = "normal"
    # All signed-in roles may select the organization department affected by the issue.
    department_id: int | None = None

    @field_validator("title", "description")
    @classmethod
    def trim_issue_text(cls, value: str, info: ValidationInfo) -> str:
        value = value.strip()
        minimum = 3 if info.field_name == "title" else 10
        if len(value) < minimum:
            label = "title" if info.field_name == "title" else "description"
            raise ValueError(f"Enter an issue {label} with at least {minimum} characters.")
        return value


class CaprModeUpdate(BaseModel):
    mode: Literal["sequential", "active", "observe"]


class IssueTriage(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    assignee: str | None = Field(default=None, max_length=120)
    admin_note: str | None = Field(default=None, max_length=1000)
    resolution_note: str | None = Field(default=None, max_length=1000)
    priority_override_reason: str | None = Field(default=None, max_length=500)
    routing_override_reason: str | None = Field(default=None, max_length=500)
    assigned_manager_id: int | None = Field(default=None, gt=0)


class TicketReassignment(BaseModel):
    assigned_manager_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A reassignment reason is required.")
        return value


class BulkTicketReassignment(TicketReassignment):
    issue_ids: list[int] = Field(min_length=1, max_length=100)

    @field_validator("issue_ids")
    @classmethod
    def unique_ticket_ids(cls, value: list[int]) -> list[int]:
        if any(issue_id <= 0 for issue_id in value) or len(set(value)) != len(value):
            raise ValueError("Choose unique, valid tickets.")
        return value


class IssueCommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    is_internal: bool = False

    @field_validator("body")
    @classmethod
    def require_nonblank_body(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a comment.")
        return value


class IssueAttachmentCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    content_base64: str = Field(min_length=4, max_length=7_000_000)


class MeUpdate(BaseModel):
    department_id: int


class MyProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    employee_id: str = Field(default="", max_length=50)
    designation: str = Field(default="", max_length=120)

    @field_validator("name")
    @classmethod
    def clean_my_profile(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank.")
        return value

    @field_validator("employee_id", "designation")
    @classmethod
    def clean_optional_profile(cls, value: str) -> str:
        return value.strip()


class UserUpdate(BaseModel):
    access_role: Literal["admin", "employee", "manager", "supervisor", "director"] | None = None
    # Kept for older clients; access_role is the canonical API field.
    role: Literal["admin", "employee", "manager", "supervisor", "director"] | None = None
    department_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    employee_id: str | None = Field(default=None, max_length=50)
    designation: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    manager_available: bool | None = None
    manager_capacity: int | None = Field(default=None, ge=1, le=500)
    manager_skills: list[str] | None = Field(default=None, max_length=30)

    @model_validator(mode="after")
    def reject_conflicting_roles(self):
        if self.access_role is not None and self.role is not None and self.access_role != self.role:
            raise ValueError("Provide one matching access role.")
        return self

    @field_validator("name", "employee_id", "designation")
    @classmethod
    def strip_profile_values(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value and value is not None:
            raise ValueError("This profile field cannot be blank.")
        return value

    @field_validator("manager_skills")
    @classmethod
    def clean_manager_skills(cls, values: list[str] | None) -> list[str] | None:
        return [value.strip() for value in values if value.strip()] if values is not None else None


class AccessRequestCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    employee_id: str = Field(default="", max_length=50)
    designation: str = Field(default="", max_length=120)
    requested_role: Literal["employee", "manager", "supervisor", "director", "admin"]
    requested_department: str = Field(default="", max_length=80)
    message: str = Field(default="", max_length=500)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("name")
    @classmethod
    def require_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter your name.")
        return value

    @field_validator("employee_id", "designation", "requested_department", "message")
    @classmethod
    def strip_optional_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_profile(self):
        if not self.employee_id:
            raise ValueError("Enter your employee ID.")
        if not self.designation:
            raise ValueError("Enter your designation.")
        return self


class AccessRequestApproval(BaseModel):
    department_id: int | None = None


class ManagerRouteUpdate(BaseModel):
    department_id: int
    category: str = Field(min_length=1, max_length=40)
    manager_id: int


class CategoryAgentRouteUpdate(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    manager_id: int


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)

    @field_validator("name")
    @classmethod
    def require_department_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter a department name with at least 2 characters.")
        return value


class SupportCategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=40)

    @field_validator("name")
    @classmethod
    def clean_category_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter a category name with at least 2 characters.")
        return value


class SupportCategoryUpdate(BaseModel):
    is_active: bool
