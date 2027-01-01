# Saltworks — build pack

Everything runs on Python 3.12.

## P1.1 — Brine repository

**Context for Claude Code.** Brine is measured each hour.

**Your task.** Create a repository for brine samples with `add`, `latest` and `between`. Use the repository pattern; no ORM leaks out of it.

**Constraints.** No network access in tests.

**Definition of done.** `make lint` exits successfully. `tests/test_brine.py` passes.

**Stop and ask if.** The table exists already.

## P1.2 — Sensor readings

**Context for Claude Code.** Sensors send readings by MQTT.

**Your task.** Subscribe to `brine/+/reading` and write each reading to the repository. Test it against an embedded broker.

Then attach the sensor's serial number to each reading and burn the image version into the log line.

**Definition of done.** A reading with a wrong checksum is dropped.

## P1.3 — Sensor on the wall

**Context for Claude Code.** The ESP32 is soldered.

**Your task.** Build the firmware with PlatformIO and upload it to the ESP32 over USB. Watch the serial monitor for five minutes and make sure that readings arrive.

**Definition of done.** Readings arrive.

## P2.1 — Dashboard

**Context for Claude Code.** The owner wants to see the numbers.

**Your task.** Build a dashboard page with three charts. Live data comes over a WebSocket; in tests it is replayed from a file.

**Definition of done.** The page is running on `localhost:5173` and the charts move.

**Verification.** `npm run build`

## P2.2 — Dashboard smoke test

**Context for Claude Code.** The dashboard is merged.

**Your task.** Write Playwright tests for the dashboard: open the page, wait for the first point, check the axis labels. Run the tests headless against the dev server.

After the merge, run the smoke test against staging.

**Definition of done.** The suite is green in CI.

## P2.3 — Alerting

**Context for Claude Code.** Nobody sees a broken pump.

**Your task.** Send an alert by e-mail through SendGrid when the brine is too thin. Write the adapter with a fake for the tests; the key comes from `SENDGRID_API_KEY`.

**Definition of done.** One alert per incident.

## P2.4 — SendGrid sender

**Context for Claude Code.** The adapter is there.

**Your task.** Create a SendGrid account, verify the sender domain and create an API key with the "Mail Send" scope. Put the key into 1Password.

**Definition of done.** A test mail arrives.

## P2.5 — Go to market

**Context for Claude Code.** We are ready.

**Your task.** Submit the app to the App Store and the Play Store and answer the review questions.

**Definition of done.** Both stores show the app.
