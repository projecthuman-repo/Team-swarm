from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Task(_message.Message):
    __slots__ = ("task_id", "role", "title", "spec_ref", "branch", "attempt", "budget_tokens", "deadline_unix", "parent_task_id", "verify_cmd", "tier", "engine", "model", "pack", "repo", "queue")
    TASK_ID_FIELD_NUMBER: _ClassVar[int]
    ROLE_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    SPEC_REF_FIELD_NUMBER: _ClassVar[int]
    BRANCH_FIELD_NUMBER: _ClassVar[int]
    ATTEMPT_FIELD_NUMBER: _ClassVar[int]
    BUDGET_TOKENS_FIELD_NUMBER: _ClassVar[int]
    DEADLINE_UNIX_FIELD_NUMBER: _ClassVar[int]
    PARENT_TASK_ID_FIELD_NUMBER: _ClassVar[int]
    VERIFY_CMD_FIELD_NUMBER: _ClassVar[int]
    TIER_FIELD_NUMBER: _ClassVar[int]
    ENGINE_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    PACK_FIELD_NUMBER: _ClassVar[int]
    REPO_FIELD_NUMBER: _ClassVar[int]
    QUEUE_FIELD_NUMBER: _ClassVar[int]
    task_id: str
    role: str
    title: str
    spec_ref: str
    branch: str
    attempt: int
    budget_tokens: int
    deadline_unix: int
    parent_task_id: str
    verify_cmd: str
    tier: str
    engine: str
    model: str
    pack: PackPrompt
    repo: str
    queue: str
    def __init__(self, task_id: _Optional[str] = ..., role: _Optional[str] = ..., title: _Optional[str] = ..., spec_ref: _Optional[str] = ..., branch: _Optional[str] = ..., attempt: _Optional[int] = ..., budget_tokens: _Optional[int] = ..., deadline_unix: _Optional[int] = ..., parent_task_id: _Optional[str] = ..., verify_cmd: _Optional[str] = ..., tier: _Optional[str] = ..., engine: _Optional[str] = ..., model: _Optional[str] = ..., pack: _Optional[_Union[PackPrompt, _Mapping]] = ..., repo: _Optional[str] = ..., queue: _Optional[str] = ...) -> None: ...

class PackPrompt(_message.Message):
    __slots__ = ("pack", "prompt", "repository", "tests", "gates", "allow_missing_gates")
    PACK_FIELD_NUMBER: _ClassVar[int]
    PROMPT_FIELD_NUMBER: _ClassVar[int]
    REPOSITORY_FIELD_NUMBER: _ClassVar[int]
    TESTS_FIELD_NUMBER: _ClassVar[int]
    GATES_FIELD_NUMBER: _ClassVar[int]
    ALLOW_MISSING_GATES_FIELD_NUMBER: _ClassVar[int]
    pack: str
    prompt: str
    repository: str
    tests: _containers.RepeatedScalarFieldContainer[str]
    gates: _containers.RepeatedScalarFieldContainer[str]
    allow_missing_gates: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, pack: _Optional[str] = ..., prompt: _Optional[str] = ..., repository: _Optional[str] = ..., tests: _Optional[_Iterable[str]] = ..., gates: _Optional[_Iterable[str]] = ..., allow_missing_gates: _Optional[_Iterable[str]] = ...) -> None: ...
