import { describe, expect, it } from 'vitest'
import { TITLE_MAX, tasksReducer, titleProblem, type Task } from './tasks.ts'

const milk: Task = { id: '1', title: 'Buy milk', status: 'todo', priority: 'normal' }
const taxes: Task = { id: '2', title: 'File taxes', status: 'doing', priority: 'high' }

describe('tasksReducer', () => {
  it('adds a trimmed task to the end, still to do', () => {
    const draft = { title: '  Call Ada ', priority: 'low' } as const
    expect(tasksReducer([milk], { type: 'added', id: '9', draft })).toEqual([
      milk,
      { id: '9', title: 'Call Ada', priority: 'low', status: 'todo' },
    ])
  })

  it('leaves the board alone when the draft is no task', () => {
    const board = [milk]
    const draft = { title: 'buy MILK', priority: 'high' } as const
    expect(tasksReducer(board, { type: 'added', id: '9', draft })).toBe(board)
  })

  it('moves one task and leaves its state before unchanged', () => {
    const board = [milk, taxes]
    const after = tasksReducer(board, { type: 'moved', id: '1', status: 'done' })
    expect(after.map((task) => task.status)).toEqual(['done', 'doing'])
    expect(board[0]).toEqual(milk)
  })

  it('removes the task with that id only', () => {
    expect(tasksReducer([milk, taxes], { type: 'removed', id: '1' })).toEqual([taxes])
  })
})

describe('titleProblem', () => {
  it.each([
    ['', 'Give the task a title.'],
    ['   ', 'Give the task a title.'],
    [' BUY milk ', 'There is already a task with this title.'],
    ['x'.repeat(TITLE_MAX + 1), 'Keep the title within 80 characters.'],
    ['x'.repeat(TITLE_MAX), null],
  ])('%j: %s', (title, problem) => {
    expect(titleProblem(title, [milk])).toBe(problem)
  })
})
