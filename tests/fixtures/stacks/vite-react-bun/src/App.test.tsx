import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import App from './App.tsx'

const column = (name: string) => within(screen.getByRole('region', { name }))

it('takes a task from the form through the board, and has it after a reload', async () => {
  const user = userEvent.setup()
  const { unmount } = render(<App />)

  await user.type(screen.getByLabelText('Title'), 'Write the report{Enter}')
  expect(column('To do').getByText('Write the report')).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Move Write the report to In progress' }))
  expect(column('To do').queryByText('Write the report')).not.toBeInTheDocument()

  unmount()
  render(<App />)
  expect(column('In progress').getByText('Write the report')).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Remove Write the report' }))
  expect(screen.queryByText('Write the report')).not.toBeInTheDocument()
})

it('hides what the filter does not ask for', async () => {
  const user = userEvent.setup()
  render(<App />)
  await user.type(screen.getByLabelText('Title'), 'Pay rent{Enter}')
  await user.type(screen.getByLabelText('Title'), 'Water plants{Enter}')

  await user.type(screen.getByRole('searchbox', { name: 'Search tasks' }), 'rent')

  expect(column('To do').getAllByRole('listitem')).toHaveLength(1)
  expect(screen.getByRole('status')).toHaveTextContent('1 of 2 tasks')
})
