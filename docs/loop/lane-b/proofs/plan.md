# Plan: due dates for the task tracker

The tracker keeps tasks without a date. We want to see what is late.

1. A task may have a due date: `Store.add` takes an optional `due` (a `datetime.date`), `Task` keeps it.
   Tasks without one behave as before.
2. `Store.overdue(today)` lists the open tasks whose due date is before `today`, the oldest first.
3. `tracker/report.py` gets a function `late_report(store, today)` that returns one line for each late
   task, with its number, its title and by how many days it is late, and the line "nothing is late"
   when there are none.

Standard library only. Every step comes with a test of its own in a new test file.
