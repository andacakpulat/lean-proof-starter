-- Claim: reversing a list twice gives the same list.

theorem reverse_twice (l : List Nat) : l.reverse.reverse = l := by
  simp
