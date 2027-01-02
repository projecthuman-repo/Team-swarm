import type { Priority, Task } from './tasks.ts'

export interface Filter {
  text: string
  priority: Priority | 'any'
}

export const NO_FILTER: Filter = { text: '', priority: 'any' }

const WEIGHT: Record<Priority, number> = { high: 0, normal: 1, low: 2 }

/** The tasks a filter shows, the urgent ones first; those of one priority keep their order. */
export function visible(tasks: readonly Task[], filter: Filter): Task[] {
  const words = filter.text.toLowerCase().split(/\s+/).filter(Boolean)
  return tasks
    .filter((task) => filter.priority === 'any' || task.priority === filter.priority)
    .filter((task) => words.every((word) => task.title.toLowerCase().includes(word)))
    .toSorted((a, b) => WEIGHT[a.priority] - WEIGHT[b.priority])
}
