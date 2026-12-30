"""One generation as the swarm makes it (finish loop F3), run inside an agent
container by scripts/finish_proofs.sh: aider's own model class, with the model
settings agent/sandbox.py gives aider. Prints the timing, and fails unless the
answer opens with the model's reasoning block and then answers."""

import json
import tempfile
import time

from aider import models

from agent import sandbox

settings = sandbox.model_settings([sandbox.MODEL])
assert settings, f"{sandbox.MODEL} gets no settings"
with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as f:
    json.dump(settings, f)  # JSON is YAML, as the sandbox writes it
models.register_models([f.name])
model = models.Model(sandbox.MODEL)
assert model.reasoning_tag == "think" and model.use_temperature == 0.6, vars(model)
start = time.time()
_, answer = model.send_completion(
    [{"role": "user", "content": "What is 2 + 2? Think in one short sentence, then answer."}],
    functions=None,
    stream=False,
)
message = answer.choices[0].message
text = message.content or ""
reasoning = getattr(message, "reasoning_content", None) or ""
if "</think>" in text:
    reasoning, _, text = text.partition("</think>")
print(f"{time.time() - start:.0f} s, {answer.usage.prompt_tokens} prompt tokens, "
      f"{answer.usage.completion_tokens} output tokens")  # fmt: skip
print("reasoning:", reasoning.strip()[:200])
print("answer:", text.strip()[:200])
assert reasoning.strip(), "no reasoning block"
assert "4" in text, "no answer after the reasoning block"
