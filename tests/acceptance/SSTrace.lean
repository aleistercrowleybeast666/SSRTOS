import SSMeter

/-!
One nonempty projection of the recorded SSBT1 rows in one replenishment
period, for one thread or one application. Owners, order and clock assumptions
are checked outside this theorem. These observations do not bound future runs.
-/
namespace SS.Trace
open SS.Meter

structure SliceData where
  start : Nat
  stop : Nat
  grant : Nat
  fraction : Nat
  expired : Nat

def elapsed (s : SliceData) : Nat := distance s.start s.stop

def valid (u δ budget paid : Nat) (s : SliceData) : Bool :=
  let e := elapsed s
  let free := budget - paid
  decide (0 < s.grant ∧ s.grant ≤ free ∧ 0 < e ∧ e ≤ maxInterval ∧
          e ≤ s.grant + δ ∧ s.fraction = (paid + e) % u ∧
          s.expired = (if free ≤ e then 1 else 0) ∧ s.start < 4294967296 ∧ s.stop < 4294967296)

def check (u δ budget final paid : Nat) : List SliceData → Bool
  | [] => decide (paid = final)
  | s :: tail => valid u δ budget paid s &&
      check u δ budget final (paid + elapsed s) tail

theorem checkSpec (u δ budget final : Nat) (xs : List SliceData) (paid : Nat) (a : Account)
    (balance : available u a = budget - paid)
    (ok : check u δ budget final paid xs = true) :
    guarded u δ a (xs.map elapsed) ∧ paid + (xs.map elapsed).sum = final := by
  induction xs generalizing paid a with
  | nil =>
    simp [check] at ok
    simp [guarded, ok]
  | cons s xs ih =>
    simp only [check, Bool.and_eq_true] at ok
    have limits := ok.1
    simp only [valid, decide_eq_true_eq] at limits
    have smaller : s.grant ≤ available u a := by rw [balance]; exact limits.2.1
    have live : 0 < a.remaining := by
      by_cases zero : a.remaining = 0
      · simp [available, zero] at smaller
        omega
      · omega
    have next : available u (charge u a (elapsed s)) = budget - (paid + elapsed s) := by
      rw [exactDebit, balance, Nat.sub_sub]
    have rest := ih (paid + elapsed s) (charge u a (elapsed s)) next ok.2
    simp only [List.map_cons, guarded, List.sum_cons]
    exact ⟨⟨live, Nat.le_trans limits.2.2.2.2.1 (Nat.add_le_add_right smaller δ), rest.1⟩,
           by rw [← Nat.add_assoc]; exact rest.2⟩

def initial (ticks : Nat) : Account := {remaining := ticks, left := 1}

def certified (u δ ticks final : Nat) (xs : List SliceData) : Prop :=
  let account := initial ticks
  let debits := xs.map elapsed
  check u δ (ticks * u) final 0 xs = true ∧
  guarded u δ account debits ∧ debits.sum = final ∧ final ≤ ticks * u + δ ∧
    (bill u account debits).counts = min cap final ∧
    available u (bill u account debits) = ticks * u - final ∧
    (bill u account debits).peak ≤ δ

theorem certify (u δ ticks final : Nat) (xs : List SliceData)
    (pos : 0 < u) (ok : check u δ (ticks * u) final 0 xs = true) :
    certified u δ ticks final xs := by
  have spec := checkSpec _ _ _ _ _ 0 (initial ticks) (by simp [initial, available]) ok
  have exactSum : (xs.map elapsed).sum = final := by simpa using spec.2
  have limit := intervalBound u δ _ _ pos spec.1
  have amount := intervalCounts u (initial ticks) (xs.map elapsed) (by simp [initial])
  have balance := intervalDebit u (initial ticks) (xs.map elapsed)
  have peak := peakBound u δ _ _ spec.1
  refine ⟨ok, spec.1, exactSum, ?_, ?_, ?_, ?_⟩
  · simpa [exactSum, available, initial] using limit
  · simpa [exactSum, initial] using amount
  · simpa only [exactSum] using balance
  · simpa [initial] using peak

#print axioms checkSpec
#print axioms certify

end SS.Trace
