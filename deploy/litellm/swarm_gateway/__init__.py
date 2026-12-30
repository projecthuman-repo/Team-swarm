"""The hosted routes of the model gateway (lane B, row B6): what is on, the ladder over
them, and the caps that hold. Runs inside the LiteLLM image, only when the gateway is
started with `make litellm-routes`.

`routes`, `ladder` and `ledger` import nothing outside the standard library, so that the
suite tests them without LiteLLM; `server` and `start` are the parts that touch it.
"""
