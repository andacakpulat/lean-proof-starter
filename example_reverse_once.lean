-- Claim: reversing a list gives the same list.

theorem reverse_once (l : List Nat) : l.reverse = l := by
  simp
