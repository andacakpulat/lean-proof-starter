# Prompt for the AI model

Paste this into any AI model, with your own theorem statement in place of the example.
The Space uses a longer version of the same rules (see `SYSTEM_PROMPT` in `app.py`).

```
Write a Lean 4 proof of the theorem below.

Rules:
- Core Lean 4 only. Do not import Mathlib.
- Keep my theorem statement exactly as written. Only replace `sorry`.
- Prefer simple tactics: omega, simp, decide, rfl, induction, cases.
- Return the complete file.

theorem my_claim (a b : Nat) : a + b = b + a := by
  sorry
```

If Lean rejects the proof, paste Lean's error message back to the model and ask it to fix the proof.
That back-and-forth is the whole loop: you state, the model proves, Lean decides.
