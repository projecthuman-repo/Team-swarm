import { PRIORITIES, STATUSES, type Task } from './tasks.ts'

const KEY = 'task-board/v1'

function isTask(value: unknown): value is Task {
  if (typeof value !== 'object' || value === null) return false
  const task = value as Record<string, unknown>
  return (
    typeof task.id === 'string' &&
    typeof task.title === 'string' &&
    STATUSES.some((status) => status === task.status) &&
    PRIORITIES.some((priority) => priority === task.priority)
  )
}

/** The tasks of the last visit. What is not a task any more is left out, not shown broken. */
export function load(storage: Storage = localStorage): Task[] {
  try {
    const said: unknown = JSON.parse(storage.getItem(KEY) ?? '[]')
    return Array.isArray(said) ? said.filter(isTask) : []
  } catch {
    return []
  }
}

export function save(tasks: readonly Task[], storage: Storage = localStorage): void {
  storage.setItem(KEY, JSON.stringify(tasks))
}
