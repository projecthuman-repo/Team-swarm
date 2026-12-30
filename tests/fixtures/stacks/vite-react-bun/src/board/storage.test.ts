import { expect, it } from 'vitest'
import { load, save } from './storage.ts'
import type { Task } from './tasks.ts'

const milk: Task = { id: '1', title: 'Buy milk', status: 'todo', priority: 'normal' }

it('reads back what it saved', () => {
  save([milk])
  expect(load()).toEqual([milk])
})

it.each(['not json', '{"id": "1"}', 'null'])('begins empty with %s in its place', (text) => {
  localStorage.setItem('task-board/v1', text)
  expect(load()).toEqual([])
})

it('leaves out what is no task', () => {
  localStorage.setItem('task-board/v1', JSON.stringify([milk, { ...milk, status: 'paused' }, 7]))
  expect(load()).toEqual([milk])
})
