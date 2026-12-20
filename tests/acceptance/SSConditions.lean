import SSMeter

/-!
Three missed source directions, under explicit invariants. Queues are
represented by ordered lists of ready IDs, and counts by natural numbers.
This file does not establish the abstraction relation on machine state.
-/
namespace SS.Conditions

def scan (allow : Nat → Bool) : Nat → List Nat → Option Nat
  | 0, _ => none
  | _, [] => none
  | n + 1, t :: ts => if allow t then some t else scan allow n ts

theorem scanFinds (allow : Nat → Bool) (id : Nat) (ok : allow id = true)
    (fuel : Nat) (ids : List Nat) (size : ids.length ≤ fuel) (mem : id ∈ ids) :
    scan allow fuel ids ≠ none := by
  induction ids generalizing fuel with
  | nil => simp at mem
  | cons t ts ih =>
    cases fuel with
    | zero => simp at size
    | succ n =>
      simp only [List.length_cons, Nat.succ_le_succ_iff] at size
      simp only [scan]
      split
      · simp
      · next no =>
        rcases List.mem_cons.mp mem with h | h
        · subst t
          contradiction
        · exact ih n size h

-- The outer list contains only bitmap-selected FIFOs, in priority order.
def first (allow : Nat → Bool) (n : Nat) : List (List Nat) → Option Nat
  | [] => none
  | q :: qs =>
    match scan allow n q with
    | some t => some t
    | none => first allow n qs

theorem firstFinds (allow : Nat → Bool) (n current : Nat) (qs : List (List Nat))
    (bounded : ∀ q ∈ qs, q.length ≤ n)
    (ready : ∃ q ∈ qs, current ∈ q) (allowed : allow current = true) :
    first allow n qs ≠ none := by
  induction qs with
  | nil => simp at ready
  | cons q qs ih =>
    obtain ⟨p, hp, mem⟩ := ready
    simp only [first]
    cases step : scan allow n q with
    | some => simp
    | none =>
      rcases List.mem_cons.mp hp with eq | tail
      · subst p
        exact False.elim ((scanFinds allow current allowed n q (bounded q (by simp)) mem) step)
      · exact ih (fun r hr => bounded r (List.mem_cons_of_mem _ hr)) ⟨p, tail, mem⟩

-- For the fast path, an occupied priority has a nonempty FIFO.
theorem fastFinds (current : Nat) (qs : List (List Nat))
    (occupied : ∀ q ∈ qs, q ≠ [])
    (ready : ∃ q ∈ qs, current ∈ q) :
    (qs.head?.bind fun q => q.head?) ≠ none := by
  cases qs with
  | nil => simp at ready
  | cons q qs =>
    have h := occupied q (by simp)
    cases q with
    | nil => contradiction
    | cons => simp

-- Account.remaining() is unbounded when left = 0. In that case
-- Account.charge short-circuits before the right operand under review.
def supply (a : Meter.Account) : Nat :=
  if a.left = 0 then 4294967295 else a.remaining

def grant (a : Meter.Account) (unit : Nat) : Nat :=
  if a.left = 0 then Meter.maxInterval
  else min (Meter.available unit a) Meter.maxInterval

inductive Admission (a : Meter.Account) (unit : Nat) : Prop where
  | ticks (eligible : 0 < supply a)
  | counts (positive : 0 < grant a unit) (valid : a.carry < unit)

theorem chargePositive (a : Meter.Account) (unit : Nat)
    (admitted : Admission a unit) (finite : a.left ≠ 0) : 0 < a.remaining := by
  cases admitted with
  | ticks eligible => simpa [supply, finite] using eligible
  | counts positive valid =>
    simp only [grant, if_neg finite] at positive
    exact (Meter.availablePositive unit a valid).mp (Nat.lt_of_lt_of_le positive (Nat.min_le_left _ _))

structure JobState where
  due : Nat
  complete : Bool

inductive Event where
  | reset (deadline : Nat)
  | finish
  | elapse (dt : Nat)
  | keep

-- Only a successful completion reaches finish. A new release after a
-- decrement is represented as two steps, elapse followed by reset.
def step (s : JobState) : Event → JobState
  | .reset d => ⟨d, false⟩
  | .finish => ⟨0, true⟩
  | .elapse dt => ⟨s.due - dt, s.complete⟩
  | .keep => s

def wellFormed (s : JobState) : Prop := s.complete = true → s.due = 0

theorem preserved (s : JobState) (e : Event) (h : wellFormed s) :
    wellFormed (step s e) := by
  cases e with
  | reset => simp [step, wellFormed]
  | finish => simp [step, wellFormed]
  | keep => exact h
  | elapse dt =>
    intro done
    change s.due - dt = 0
    rw [h done, Nat.zero_sub]

theorem sequence (s : JobState) (events : List Event) (h : wellFormed s) :
    wellFormed (events.foldl step s) := by
  induction events generalizing s with
  | nil => exact h
  | cons e rest ih => exact ih _ (preserved s e h)

theorem deadlinePending (deadline : Nat) (events : List Event) :
    let s := events.foldl step (JobState.mk deadline false)
    s.due ≠ 0 → s.complete = false := by
  dsimp
  have valid := sequence ⟨deadline, false⟩ events (by simp [wellFormed])
  intro due
  exact Bool.eq_false_iff.mpr (fun complete => due (valid complete))

-- The premises matter. Empty membership, an expired budget, or a malformed
-- job record really can admit the opposite result in these small models.
example : first (fun _ => true) 1 [[]] = none := by decide
example : grant ⟨0, 1, 0, 0, 0, 0, 0, 0⟩ 10 = 0 := by decide
example : ¬ wellFormed ⟨1, true⟩ := by simp [wellFormed]

#print axioms scanFinds
#print axioms firstFinds
#print axioms fastFinds
#print axioms chargePositive
#print axioms preserved
#print axioms sequence
#print axioms deadlinePending

end SS.Conditions
