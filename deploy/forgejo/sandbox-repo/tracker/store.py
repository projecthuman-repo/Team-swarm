"""An in-memory task store."""

from dataclasses import dataclass, field


@dataclass
class Task:
    id: int
    title: str
    role: str = "backend"
    done: bool = False


@dataclass
class Store:
    tasks: dict[int, Task] = field(default_factory=dict)

    def add(self, title: str, role: str = "backend") -> Task:
        if not title.strip():
            raise ValueError("a task needs a title")
        task = Task(id=len(self.tasks) + 1, title=title.strip(), role=role)
        self.tasks[task.id] = task
        return task

    def finish(self, task_id: int) -> Task:
        task = self.tasks[task_id]
        task.done = True
        return task

    def open_tasks(self, role: str | None = None) -> list[Task]:
        return [t for t in self.tasks.values() if not t.done and role in (None, t.role)]
