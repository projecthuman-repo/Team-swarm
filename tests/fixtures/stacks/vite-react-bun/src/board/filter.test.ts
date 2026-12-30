import { expect, it } from 'vitest'
import { NO_FILTER, visible } from './filter.ts'
import type { Task } from './tasks.ts'

const tasks: Task[] = [
  { id: 'a', title: 'Water the plants', status: 'todo', priority: 'low' },
  { id: 'b', title: 'Repot the big plant', status: 'doing', priority: 'high' },
  { id: 'c', title: 'Plan the week', status: 'todo', priority: 'normal' },
  { id: 'd', title: 'Pay rent', status: 'done', priority: 'high' },
]
const ids = (shown: Task[]) => shown.map((task) => task.id).join('')

it('puts the urgent ones first and keeps the order within a priority', () => {
  expect(ids(visible(tasks, NO_FILTER))).toBe('bdca')
})

it('asks for every word, in any order and case', () => {
  expect(ids(visible(tasks, { text: ' PLANT the ', priority: 'any' }))).toBe('ba')
})

it('joins text and priority', () => {
  expect(ids(visible(tasks, { text: 'plant', priority: 'high' }))).toBe('b')
})

it('does not sort the list it was given', () => {
  visible(tasks, NO_FILTER)
  expect(ids(tasks)).toBe('abcd')
})
