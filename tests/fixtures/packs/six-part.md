# Add a health endpoint

## Goal
`GET /health` answers 200 with the version.

## You will need
- Python 3.12
- `app/server.py`

## Steps
1. Add the route.
2. Add the test.

## Expected
`curl localhost:8000/health` prints `{"version": "1.0"}`.

## If it fails
Read the server's log; the route is registered in `create_app`.

## Acceptance
- `tests/test_health.py::test_health_names_the_version` passes
- Gates: full
