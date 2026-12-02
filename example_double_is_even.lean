-- Claim: n + n is always even.

theorem double_is_even (n : Nat) : (n + n) % 2 = 0 := by
  omega
