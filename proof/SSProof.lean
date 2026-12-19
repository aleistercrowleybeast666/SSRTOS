import Std

namespace SS

def inRange (base size addr len : Nat) : Prop :=
  base ≤ addr ∧ 0 < len ∧ len ≤ size ∧ addr - base ≤ size - len

theorem endWithinRegion (base size addr len : Nat) (h : inRange base size addr len) :
    addr + len ≤ base + size := by
  unfold inRange at h
  omega

#print axioms endWithinRegion
end SS
