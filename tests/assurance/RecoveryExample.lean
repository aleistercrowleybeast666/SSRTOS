import SSAssurance

/- A teaching example for P08. The checked readback is AFTER cancellation,
   before reusing the old application's state. It is not the argument passed
   to Life::begin. This file does not claim that ARM implements this check. -/
namespace SS.RecoveryExample
open SS.Assurance

/-- A reported bit may be pessimistic. It must not hide a live hazard. -/
def Covers (reported real : Hazards) : Prop :=
  (real.dma → reported.dma) ∧ (real.transaction → reported.transaction) ∧
  (real.commit → reported.commit) ∧ (real.lock → reported.lock)

private theorem clearOfCovers {reported real : Hazards}
    (covers : Covers reported real) (ok : isolated reported = true) :
    isolated real = true := by
  simp [isolated] at ok ⊢
  rcases covers with ⟨hd, ht, hc, hl⟩
  rcases ok with ⟨⟨⟨sd, st⟩, sc⟩, sl⟩
  simp [sd, st, sc, sl] at hd ht hc hl
  exact ⟨⟨⟨hd, ht⟩, hc⟩, hl⟩

/-- 0 is the final observation, reuse is the first resource reuse. Every
    relevant transition, including an interrupt or hardware event, must be
    represented in the interval. New old-generation hazards must be excluded. -/
theorem clearUntilReuse (reported : Hazards) (real : Nat → Hazards) (reuse : Nat)
    (accepted : finishCleanup .stopping true (isolated reported) = .starting)
    (sample : Covers reported (real 0))
    (frozen : ∀ k, k < reuse → Covers (real k) (real (k+1))) :
    ∀ k, k ≤ reuse → isolated (real k) = true := by
  have ok : isolated reported = true := by
    cases clean : isolated reported <;> simp_all [finishCleanup]
  intro k
  induction k with
  | zero => exact fun _ => clearOfCovers sample ok
  | succ k ih =>
    intro bound
    exact clearOfCovers (frozen k bound) (ih (Nat.le_of_succ_le bound))

private def quiet : Hazards := ⟨false, false, false, false⟩
private def busy : Hazards := ⟨true, false, false, false⟩

/-- An all-clear input can admit a transition even though DMA is still busy.
    The normal ARM cancellation path may still stop it before memory reuse. -/
theorem missedDma :
    beginChecked .running .restart quiet = (.ok, .stopping) ∧
    finishCleanup .stopping true (isolated quiet) = .starting ∧
    ¬ Covers quiet busy ∧ isolated busy = false := by
  simp [Covers, quiet, busy, isolated, beginChecked, beginLife, finishCleanup]

private def appears : Nat → Hazards
  | 0 => quiet
  | _ + 1 => busy

/-- A correct read at 0 can be stale when the resource is reused at 1.
    Checking at 1 would reject the same restart. -/
theorem staleRead :
    Covers quiet (appears 0) ∧
    finishCleanup .stopping true (isolated quiet) = .starting ∧
    ¬ Covers (appears 0) (appears 1) ∧ isolated (appears 1) = false ∧
    finishCleanup .stopping true (isolated (appears 1)) = .faulted := by
  simp [appears, Covers, quiet, busy, isolated, finishCleanup]

#print axioms clearUntilReuse
#print axioms missedDma
#print axioms staleRead

end SS.RecoveryExample
