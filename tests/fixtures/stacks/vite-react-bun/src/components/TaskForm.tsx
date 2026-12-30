import { useId, useState, type SubmitEvent } from 'react'
import { PRIORITIES, titleProblem, type Draft, type Priority, type Task } from '@/board/tasks.ts'

interface Props {
  tasks: readonly Task[]
  onAdd: (draft: Draft) => void
}

export function TaskForm({ tasks, onAdd }: Props) {
  const id = useId()
  const [title, setTitle] = useState('')
  const [priority, setPriority] = useState<Priority>('normal')
  const [problem, setProblem] = useState<string | null>(null)

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const found = titleProblem(title, tasks)
    setProblem(found)
    if (found) return
    onAdd({ title, priority })
    setTitle('')
    setPriority('normal')
  }

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label="New task"
      className="flex flex-wrap items-start gap-4 rounded-lg bg-white p-4 shadow-sm"
    >
      <div className="min-w-60 flex-1">
        <label htmlFor={`${id}-title`} className="block text-sm font-medium">
          Title
        </label>
        <input
          id={`${id}-title`}
          value={title}
          onChange={(event) => {
            setTitle(event.target.value)
            setProblem(null)
          }}
          aria-invalid={problem !== null}
          aria-describedby={problem ? `${id}-problem` : undefined}
          className="mt-1 w-full rounded border border-slate-300 px-3 py-2 aria-invalid:border-red-600"
        />
        {problem && (
          <p id={`${id}-problem`} role="alert" className="mt-1 text-sm text-red-700">
            {problem}
          </p>
        )}
      </div>
      <div>
        <label htmlFor={`${id}-priority`} className="block text-sm font-medium">
          Priority
        </label>
        <select
          id={`${id}-priority`}
          value={priority}
          onChange={(event) => {
            setPriority(event.target.value as Priority)
          }}
          className="mt-1 rounded border border-slate-300 px-3 py-2"
        >
          {PRIORITIES.map((one) => (
            <option key={one}>{one}</option>
          ))}
        </select>
      </div>
      <button className="mt-6 rounded bg-brand px-4 py-2 font-medium text-white hover:opacity-90">
        Add task
      </button>
    </form>
  )
}
