import SSProof

/-! Supplemental models for the library API. These theorems do not assert
    that the caller samples hazards correctly, or that a DMA engine stops. -/
namespace SS.Assurance

-- Faults since the last explicit acknowledgement of health. Compare the
-- pre-increment count, even when the configured maximum is itself 255.
def retry (prior limit : Nat) : Bool := decide (prior < limit)

def counter : Nat → Nat
  | 0 => 0
  | n + 1 => min (counter n + 1) 255

theorem counterExact (n : Nat) : counter n = min n 255 := by
  induction n with
  | zero => rfl
  | succ n ih => rw [counter, ih]; omega

theorem retryExact (n limit : Nat) (u8limit : limit ≤ 255) :
    retry (counter n) limit = true ↔ n < limit := by
  simp only [retry, decide_eq_true_eq, counterExact]
  omega

theorem retryClosed (n more limit : Nat) (u8limit : limit ≤ 255)
    (blocked : retry (counter n) limit = false) :
    retry (counter (n + more)) limit = false := by
  simp only [retry, decide_eq_false_iff_not, counterExact] at *
  omega

theorem oldPolicyAgreesBelowMax (n limit : Nat) (lt : limit < 255) :
    retry (counter n) limit = decide (counter (n+1) ≤ limit) := by
  simp only [retry, counterExact, decide_eq_decide]
  omega

theorem saturatedBoundary :
    retry (counter 255) 255 = false ∧ counter 256 = 255 := by
  rw [counterExact, counterExact]
  decide

structure Hazards where
  dma : Bool
  transaction : Bool
  commit : Bool
  lock : Bool

def isolated (h : Hazards) := !(h.dma || h.transaction || h.commit || h.lock)

inductive Result where
  | ok | state | busy
  deriving DecidableEq

def beginChecked (p : Phase) (a : Action) (h : Hazards) : Result × Phase :=
  match beginLife p a with
  | none => (.state, p)
  | some q => if isolated h then (.ok, q) else (.busy, .faulted)

theorem forbiddenPreserves (p : Phase) (a : Action) (h : Hazards)
    (no : beginLife p a = none) : beginChecked p a h = (.state, p) := by
  simp [beginChecked, no]

theorem hazardQuarantines (p q : Phase) (a : Action) (h : Hazards)
    (yes : beginLife p a = some q)
    (openHazard : h.dma ∨ h.transaction ∨ h.commit ∨ h.lock) :
    beginChecked p a h = (.busy, .faulted) := by
  rcases openHazard with active | active | active | active <;>
    simp [beginChecked, yes, isolated, active]

theorem resumeNeedsPaused (p : Phase) (h : Hazards)
    (ok : beginChecked p .resume h = (.ok, .running)) :
    p = .paused ∧ isolated h = true := by
  cases p <;> cases safe : isolated h <;> simp_all [beginChecked, beginLife]

theorem restartNeedsCleanup (p q : Phase) (h : Hazards)
    (ok : beginChecked p .restart h = (.ok, q)) :
    q = .stopping ∧ isolated h = true := by
  cases p <;> cases safe : isolated h <;> simp_all [beginChecked, beginLife]

#print axioms counterExact
#print axioms retryExact
#print axioms retryClosed
#print axioms oldPolicyAgreesBelowMax
#print axioms saturatedBoundary
#print axioms forbiddenPreserves
#print axioms hazardQuarantines
#print axioms resumeNeedsPaused
#print axioms restartNeedsCleanup

end SS.Assurance
