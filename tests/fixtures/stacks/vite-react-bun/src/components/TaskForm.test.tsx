import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { Task } from '@/board/tasks.ts'
import { TaskForm } from './TaskForm.tsx'

const milk: Task = { id: '1', title: 'Buy milk', status: 'todo', priority: 'normal' }

it('hands over what was typed and begins again', async () => {
  const user = userEvent.setup()
  const onAdd = vi.fn()
  render(<TaskForm tasks={[]} onAdd={onAdd} />)

  await user.type(screen.getByLabelText('Title'), 'Call Ada')
  await user.selectOptions(screen.getByLabelText('Priority'), 'high')
  await user.keyboard('{Enter}')
  await user.click(screen.getByRole('button', { name: 'Add task' }))

  expect(onAdd).toHaveBeenCalledExactlyOnceWith({ title: 'Call Ada', priority: 'high' })
  expect(screen.getByLabelText('Title')).toHaveValue('')
  expect(screen.getByLabelText('Priority')).toHaveValue('normal')
})

it('says what is wrong, where a screen reader hears it, until it is changed', async () => {
  const user = userEvent.setup()
  const onAdd = vi.fn()
  render(<TaskForm tasks={[milk]} onAdd={onAdd} />)
  const title = screen.getByLabelText('Title')

  await user.type(title, 'buy milk{Enter}')

  expect(onAdd).not.toHaveBeenCalled()
  expect(title).toBeInvalid()
  expect(title).toHaveAccessibleDescription('There is already a task with this title.')

  await user.type(title, ' again')

  expect(title).toBeValid()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
