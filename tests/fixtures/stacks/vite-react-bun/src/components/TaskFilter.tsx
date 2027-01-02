import { NO_FILTER, type Filter } from '@/board/filter.ts'
import { PRIORITIES } from '@/board/tasks.ts'

interface Props {
  filter: Filter
  shown: number
  total: number
  onChange: (filter: Filter) => void
}

export function TaskFilter({ filter, shown, total, onChange }: Props) {
  const active = filter.text.trim() !== '' || filter.priority !== 'any'

  return (
    <div role="search" className="flex flex-wrap items-center gap-4">
      <input
        type="search"
        aria-label="Search tasks"
        placeholder="Search"
        value={filter.text}
        onChange={(event) => {
          onChange({ ...filter, text: event.target.value })
        }}
        className="rounded border border-slate-300 px-3 py-1.5"
      />
      <fieldset className="flex gap-2">
        <legend className="sr-only">Priority</legend>
        {(['any', ...PRIORITIES] as const).map((priority) => (
          <label
            key={priority}
            className="cursor-pointer rounded-full px-3 py-1 text-sm has-checked:bg-brand-soft has-checked:font-medium"
          >
            <input
              type="radio"
              name="priority"
              className="sr-only"
              checked={filter.priority === priority}
              onChange={() => {
                onChange({ ...filter, priority })
              }}
            />
            {priority}
          </label>
        ))}
      </fieldset>
      <p role="status" className="text-sm text-slate-600">
        {active ? `${String(shown)} of ${String(total)} tasks` : `${String(total)} tasks`}
      </p>
      {active && (
        <button
          type="button"
          onClick={() => {
            onChange(NO_FILTER)
          }}
          className="text-sm text-brand underline"
        >
          Show all
        </button>
      )}
    </div>
  )
}
