import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { NO_FILTER } from '@/board/filter.ts'
import { TaskFilter } from './TaskFilter.tsx'

it('changes one part of the filter and keeps the other', async () => {
  const onChange = vi.fn()
  render(
    <TaskFilter filter={{ text: 'milk', priority: 'any' }} shown={1} total={3} onChange={onChange} />,
  )

  await userEvent.click(screen.getByRole('radio', { name: 'high' }))

  expect(onChange).toHaveBeenCalledExactlyOnceWith({ text: 'milk', priority: 'high' })
  expect(screen.getByRole('status')).toHaveTextContent('1 of 3 tasks')
})

it('offers the way back only when something is hidden', async () => {
  const onChange = vi.fn()
  const { rerender } = render(
    <TaskFilter filter={NO_FILTER} shown={3} total={3} onChange={onChange} />,
  )
  expect(screen.queryByRole('button', { name: 'Show all' })).not.toBeInTheDocument()

  rerender(
    <TaskFilter filter={{ text: '', priority: 'low' }} shown={0} total={3} onChange={onChange} />,
  )
  await userEvent.click(screen.getByRole('button', { name: 'Show all' }))

  expect(onChange).toHaveBeenCalledExactlyOnceWith(NO_FILTER)
})
