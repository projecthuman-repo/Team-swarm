import { useId } from 'react'
import { STATUSES, type Status, type Task } from '@/board/tasks.ts'

const HEADING: Record<Status, string> = { todo: 'To do', doing: 'In progress', done: 'Done' }

interface Props {
  status: Status
  tasks: readonly Task[]
  onMove: (id: string, status: Status) => void
  onRemove: (id: string) => void
}

export function TaskColumn({ status, tasks, onMove, onRemove }: Props) {
  const heading = useId()
  const here = STATUSES.indexOf(status)
  const next = STATUSES[here + 1]
  const before = STATUSES[here - 1]

  return (
    <section aria-labelledby={heading} className="rounded-lg bg-slate-100 p-4">
      <h2 id={heading} className="font-semibold">
        {HEADING[status]}
      </h2>
      <ul className="mt-3 space-y-2">
        {tasks.map((task) => (
          <li key={task.id} className="rounded bg-white p-3 shadow-sm">
            <p className={task.priority === 'high' ? 'font-semibold' : undefined}>{task.title}</p>
            <div className="mt-2 flex gap-3 text-sm text-brand">
              {before && (
                <button
                  type="button"
                  aria-label={`Move ${task.title} back to ${HEADING[before]}`}
                  onClick={() => {
                    onMove(task.id, before)
                  }}
                >
                  Back
                </button>
              )}
              {next && (
                <button
                  type="button"
                  aria-label={`Move ${task.title} to ${HEADING[next]}`}
                  onClick={() => {
                    onMove(task.id, next)
                  }}
                >
                  {HEADING[next]}
                </button>
              )}
              <button
                type="button"
                aria-label={`Remove ${task.title}`}
                className="ml-auto text-slate-500"
                onClick={() => {
                  onRemove(task.id)
                }}
              >
                Remove
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
