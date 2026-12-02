/-
  Your turn.

  1. Replace the statement below with your own claim.
  2. Ask an AI model to write the proof (see PROMPT.md) and paste it over `sorry`.
  3. Run:  sh check.sh YourClaim.lean

  Lean accepts the file only if every step follows.
  `sorry` means "no proof yet", so this file is reported as NOT PROVED until you replace it.
-/

theorem my_claim (a b : Nat) : a + b = b + a := by
  sorry
