import Std

/-!
A small executable scheduling contract for the four bare CPU probes.
One step charges the previous worker, records deadline/limit events,
and replenishes at the right edge. Three always-ready, non-cooperative
jobs deliberately miss every deadline. The idle code is 3.
-/
namespace SS

structure ProbeSupply where
  phase : Nat
  high : Nat
  a : Nat
  b : Nat
  deriving DecidableEq

def probeInitial : ProbeSupply := ⟨0, 2, 3, 4⟩

def probeDispatch (s : ProbeSupply) : Nat :=
  if s.phase < 4 then
    if s.a = 0 then 3 else if s.high > 0 then 0 else 1
  else if s.b = 0 then 3 else 2

def probeDebit (s : ProbeSupply) : ProbeSupply :=
  let j := probeDispatch s
  ⟨s.phase + 1, s.high - (if j = 0 then 1 else 0),
   s.a - (if j < 2 then 1 else 0), s.b - (if j = 2 then 1 else 0)⟩

def probeNext (s : ProbeSupply) : ProbeSupply :=
  let d := probeDebit s
  if d.phase = 8 then probeInitial else d

def probeCode (s : ProbeSupply) : Nat :=
  let d := probeDebit s
  let miss := if d.phase = 2 then 1 else if d.phase = 3 then 2 else if d.phase = 8 then 4 else 0
  probeDispatch s +
    (if s.high > 0 ∧ d.high = 0 then 4 else 0) +
    (if (s.a > 0 ∧ d.a = 0) ∨ (s.b > 0 ∧ d.b = 0) then 8 else 0) +
    miss * 16 + (if d.phase = 8 then 128 else 0)

def probeAfter : Nat → ProbeSupply → ProbeSupply
  | 0, s => s
  | n+1, s => probeAfter n (probeNext s)

def probeTrace : Nat → ProbeSupply → List Nat
  | 0, _ => []
  | n+1, s => probeCode s :: probeTrace n (probeNext s)

def probeOracle : List Nat := [0, 20, 41, 3, 2, 2, 2, 202]

theorem probeEight :
    probeAfter 8 probeInitial = probeInitial ∧
    probeTrace 8 probeInitial = probeOracle := by decide

theorem probeAfterAdd (n m : Nat) (s : ProbeSupply) :
    probeAfter (n+m) s = probeAfter m (probeAfter n s) := by
  induction n generalizing s with
  | zero => simp [probeAfter]
  | succ n ih => simp only [Nat.succ_add, probeAfter, ih]

theorem probeTraceAdd (n m : Nat) (s : ProbeSupply) :
    probeTrace (n+m) s = probeTrace n s ++ probeTrace m (probeAfter n s) := by
  induction n generalizing s with
  | zero => simp [probeAfter, probeTrace]
  | succ n ih => simp only [Nat.succ_add, probeTrace, probeAfter, ih, List.cons_append]

theorem probeRestores (n : Nat) : probeAfter (8*n) probeInitial = probeInitial := by
  induction n with
  | zero => rfl
  | succ n ih => rw [Nat.mul_succ, probeAfterAdd, ih, probeEight.1]

theorem probePeriodic (n : Nat) :
    probeTrace (8*n) probeInitial = (List.replicate n probeOracle).flatten := by
  induction n with
  | zero => rfl
  | succ n ih =>
    rw [Nat.mul_succ, Nat.add_comm, probeTraceAdd, probeEight.1, probeEight.2, ih]
    simp [List.replicate_succ]

def probeCharge (id : Nat) (xs : List Nat) := (xs.map (· % 4)).count id

theorem probeCharges (id n : Nat) :
    probeCharge id (probeTrace (8*n) probeInitial) = n * probeCharge id probeOracle := by
  induction n with
  | zero => simp [probeCharge, probeTrace]
  | succ n ih =>
    rw [Nat.mul_succ, probeTraceAdd, probeRestores, probeEight.2]
    simp only [probeCharge, List.map_append, List.count_append] at ih ⊢
    rw [ih, Nat.succ_mul]

theorem probeQuotas (n : Nat) :
    let xs := probeTrace (8*n) probeInitial
    probeCharge 0 xs = n*2 ∧ probeCharge 1 xs = n ∧
    probeCharge 2 xs = n*4 ∧ probeCharge 3 xs = n := by
  dsimp only
  rw [probeCharges, probeCharges, probeCharges, probeCharges]
  simp [probeCharge, probeOracle]

theorem probeClock (n : Nat) :
    (4294966784 + (n+1)) % 4294967296 =
    ((4294966784 + n) % 4294967296 + 1) % 4294967296 := by
  rw [← Nat.add_assoc, Nat.mod_add_mod]

theorem probeFinish :
    (4294966784 + 8*128) % 4294967296 = 512 ∧
    probeCharge 2 (probeTrace (8*128) probeInitial) = 512 := by
  exact ⟨by decide, (probeQuotas 128).2.2.1⟩

#print axioms probeEight
#print axioms probeAfterAdd
#print axioms probeTraceAdd
#print axioms probeRestores
#print axioms probePeriodic
#print axioms probeCharges
#print axioms probeQuotas
#print axioms probeClock
#print axioms probeFinish

end SS
