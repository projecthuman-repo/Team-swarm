export const STATUSES = ['todo', 'doing', 'done'] as const
export type Status = (typeof STATUSES)[number]

export const PRIORITIES = ['low', 'normal', 'high'] as const
export type Priority = (typeof PRIORITIES)[number]

export interface Task {
  id: string
  title: string
  status: Status
  priority: Priority
}

export interface Draft {
  title: string
  priority: Priority
}

export type Action =
  | { type: 'added'; id: string; draft: Draft }
  | { type: 'moved'; id: string; status: Status }
  | { type: 'removed'; id: string }

export const TITLE_MAX = 80

/** What is wrong with a title, or null: the form shows it, the reducer stands on it. */
export function titleProblem(title: string, tasks: readonly Task[]): string | null {
  const wanted = title.trim()
  if (wanted === '') return 'Give the task a title.'
  if (wanted.length > TITLE_MAX) return `Keep the title within ${String(TITLE_MAX)} characters.`
  const same = tasks.some((task) => task.title.toLowerCase() === wanted.toLowerCase())
  return same ? 'There is already a task with this title.' : null
}

export function tasksReducer(tasks: Task[], action: Action): Task[] {
  switch (action.type) {
    case 'added': {
      const { title, priority } = action.draft
      if (titleProblem(title, tasks)) return tasks
      return [...tasks, { id: action.id, title: title.trim(), priority, status: 'todo' }]
    }
    case 'moved':
      return tasks.map((task) =>
        task.id === action.id ? { ...task, status: action.status } : task,
      )
    case 'removed':
      return tasks.filter((task) => task.id !== action.id)
  }
}
