import { useEffect, useReducer, useState } from 'react'
import { NO_FILTER, visible, type Filter } from './board/filter.ts'
import { load, save } from './board/storage.ts'
import { STATUSES, tasksReducer } from './board/tasks.ts'
import { TaskColumn } from './components/TaskColumn.tsx'
import { TaskFilter } from './components/TaskFilter.tsx'
import { TaskForm } from './components/TaskForm.tsx'

export default function App() {
  const [tasks, dispatch] = useReducer(tasksReducer, undefined, () => load())
  const [filter, setFilter] = useState<Filter>(NO_FILTER)
  const shown = visible(tasks, filter)

  useEffect(() => {
    save(tasks)
  }, [tasks])

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <h1 className="text-2xl font-bold">Task board</h1>
      <TaskForm
        tasks={tasks}
        onAdd={(draft) => {
          dispatch({ type: 'added', id: crypto.randomUUID(), draft })
        }}
      />
      <TaskFilter filter={filter} shown={shown.length} total={tasks.length} onChange={setFilter} />
      <div className="grid gap-4 md:grid-cols-3">
        {STATUSES.map((status) => (
          <TaskColumn
            key={status}
            status={status}
            tasks={shown.filter((task) => task.status === status)}
            onMove={(id, to) => {
              dispatch({ type: 'moved', id, status: to })
            }}
            onRemove={(id) => {
              dispatch({ type: 'removed', id })
            }}
          />
        ))}
      </div>
    </main>
  )
}
