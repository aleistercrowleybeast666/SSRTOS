import Std

/-!
A timer contract in CPU cycles. The count source and CPU need not share
a frequency, but the chosen period must be integral in both domains.
For a separate timer the declared cycle ratio is assumed stable throughout
the analyzed interval. A lower bound on core frequency converts to time.
-/
namespace SS

inductive RtTimerKind where
  | sysTick | counter
  deriving DecidableEq

structure RtTimer where
  kind : RtTimerKind
  coreHz : Nat
  sourceHz : Nat
  tickHz : Nat
  cycles : Nat
  counts : Nat
  deriving DecidableEq

def rtTimerValid (t : RtTimer) : Bool :=
  decide (0 < t.tickHz ∧ 0 < t.cycles ∧ 0 < t.counts ∧
    t.coreHz = t.tickHz * t.cycles ∧ t.sourceHz = t.tickHz * t.counts ∧
    (t.kind = .sysTick → t.sourceHz = t.coreHz ∧ t.cycles = t.counts ∧
      2 ≤ t.counts ∧ t.counts ≤ 16777216))

def RtTimerFacts (t : RtTimer) : Prop :=
  0 < t.coreHz ∧ 0 < t.sourceHz ∧ 0 < t.tickHz ∧ 0 < t.cycles ∧
  (∀ k, (k * t.cycles) * t.sourceHz = (k * t.counts) * t.coreHz) ∧
  (t.kind = .sysTick → 0 < t.counts-1 ∧ t.counts-1 < 16777216 ∧
    (t.counts-1)+1 = t.cycles)

theorem rtTimerSound (t : RtTimer) (ok : rtTimerValid t = true) : RtTimerFacts t := by
  simp only [rtTimerValid, decide_eq_true_eq] at ok
  obtain ⟨hz,period,source,cpu,timer,st⟩ := ok
  refine ⟨cpu.symm ▸ Nat.mul_pos hz period, timer.symm ▸ Nat.mul_pos hz source,
    hz,period,?_,?_⟩
  · intro k
    rw [timer,cpu]
    simp only [Nat.mul_assoc, Nat.mul_comm, Nat.mul_left_comm]
  · intro arm
    have reload := st arm
    omega

def rtCeiling (n q : Nat) := (n + q - 1) / q

theorem rtRoundUp (n q : Nat) (pos : 0 < q) :
    n ≤ rtCeiling n q * q ∧ (∀ r, n ≤ r*q → rtCeiling n q ≤ r) := by
  unfold rtCeiling
  have rem := Nat.mod_lt (n+q-1) pos
  have eq := Nat.mod_add_div (n+q-1) q
  rw [Nat.mul_comm q] at eq
  refine ⟨by omega,?_⟩
  intro r covers
  by_cases small : (n+q-1)/q ≤ r
  · exact small
  · have large := Nat.mul_le_mul_right q (show r+1 ≤ (n+q-1)/q by omega)
    rw [Nat.add_mul,Nat.one_mul] at large
    omega

structure RtCost where
  delivery : Nat
  masked : Nat
  higher : Nat
  exception : Nat
  tick : Nat
  dispatch : Nat
  fpu : Nat
  mpu : Nat
  memory : Nat
  contention : Nat

def rtDelay (x : RtCost) : Nat :=
  x.delivery + x.masked + x.higher + x.exception + x.tick +
  x.dispatch + x.fpu + x.mpu + x.memory + x.contention

def RtWithin (x b : RtCost) : Prop :=
  x.delivery ≤ b.delivery ∧ x.masked ≤ b.masked ∧ x.higher ≤ b.higher ∧
  x.exception ≤ b.exception ∧ x.tick ≤ b.tick ∧ x.dispatch ≤ b.dispatch ∧
  x.fpu ≤ b.fpu ∧ x.mpu ≤ b.mpu ∧ x.memory ≤ b.memory ∧ x.contention ≤ b.contention

theorem rtDelayBound (x b : RtCost) (bounded : RtWithin x b) :
    rtDelay x ≤ rtDelay b := by
  unfold rtDelay
  unfold RtWithin at bounded
  omega

/-- A bound on the entire response to an ideal tick edge, including return
    to an eligible context, strictly separates successive pending events. -/
theorem rtBeforeNextEdge (k start period : Nat) (x b : RtCost) (bounded : RtWithin x b)
    (fit : rtDelay b < period) :
    start + k * period + rtDelay x < start + (k+1)*period := by
  have le := rtDelayBound x b bounded
  rw [Nat.add_mul,Nat.one_mul]
  omega

def rtNs (cycles lowerHz : Nat) := rtCeiling (cycles * 1000000000) lowerHz

theorem rtConservativeNs (actual bound lowerHz hz : Nat)
    (within : actual ≤ bound) (positive : 0 < lowerHz) (frequency : lowerHz ≤ hz) :
    actual * 1000000000 ≤ rtNs bound lowerHz * hz := by
  exact Nat.le_trans (Nat.mul_le_mul_right _ within)
    (Nat.le_trans (rtRoundUp (bound*1000000000) lowerHz positive).1
      (Nat.mul_le_mul_left _ frequency))

/-- One continuous execution interval in a single budget epoch. The
    accounted ticks must include every edge after start whose latest
    service time is at or before stop. -/
structure RtSlice where
  start : Nat
  stop : Nat
  paid : Nat

def RtAccounted (period lag : Nat) (s : RtSlice) : Prop :=
  ∀ k : Nat, k * period + lag ≤ s.stop → k ≤ s.start / period + s.paid

def rtRunCycles (s : RtSlice) := s.stop - s.start

theorem rtSliceBound (period lag : Nat) (s : RtSlice) (positive : 0 < period)
    (charged : RtAccounted period lag s) :
    rtRunCycles s ≤ s.paid*period + (period-1+lag) := by
  have next : s.stop < (s.start / period + s.paid + 1)*period + lag := by
    have rule := charged (s.start / period + s.paid + 1)
    omega
  have floor := Nat.div_mul_le_self s.start period
  rw [Nat.add_mul, Nat.add_mul, Nat.one_mul] at next
  unfold rtRunCycles
  omega

theorem rtFragmentBound (period lag : Nat) (xs : List RtSlice) (positive : 0 < period)
    (charged : ∀ s ∈ xs, RtAccounted period lag s) :
    (xs.map rtRunCycles).sum ≤ (xs.map RtSlice.paid).sum * period +
      xs.length * (period - 1 + lag) := by
  induction xs with
  | nil => simp
  | cons s rest ih =>
    have one := rtSliceBound period lag s positive (charged s (by simp))
    have more := ih fun y hy => charged y (List.mem_cons_of_mem _ hy)
    simp only [List.map_cons, List.sum_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
    omega

/-- No total bound follows just from the number of charged ticks. Each
    slice can start at a tick and finish one cycle before the next edge. -/
theorem rtSubTickExample (p k : Nat) (period : 1 < p) :
    ∃ s, RtAccounted p 0 s ∧ s.paid = 0 ∧ s.start = k*p ∧ rtRunCycles s = p-1 := by
  refine ⟨⟨k*p,k*p+(p-1),0⟩,?_,rfl,rfl,?_⟩
  · intro j before
    simp only [Nat.add_zero, Nat.mul_div_cancel _ (show 0 < p by omega)] at before ⊢
    by_cases ok : j ≤ k
    · exact ok
    · have after := Nat.mul_le_mul_right p (show k+1 ≤ j by omega)
      rw [Nat.add_mul,Nat.one_mul] at after
      omega
  · simp only [rtRunCycles]
    omega

def rtStopCycles (t : RtTimer) (b : RtCost) := t.cycles - 1 + rtDelay b

def rtChargeBound (t : RtTimer) (b : RtCost) (budget intervals : Nat) :=
  budget * t.cycles + intervals * rtStopCycles t b

def rtLatencyValid (t : RtTimer) (b : RtCost) (lowerHz limitNs : Nat) : Bool :=
  rtTimerValid t && decide (0 < lowerHz ∧ lowerHz ≤ t.coreHz ∧ rtDelay b < t.cycles ∧
     rtNs (rtStopCycles t b) lowerHz ≤ limitNs)

def RtLatencyFacts (t : RtTimer) (b : RtCost) (lowerHz limitNs : Nat) : Prop :=
  RtTimerFacts t ∧
  (∀ k anchor x, RtWithin x b →
    anchor + k * t.cycles + rtDelay x < anchor + (k+1) * t.cycles) ∧
  (∀ hz sample x, lowerHz ≤ hz → sample < t.cycles → RtWithin x b →
    (sample + rtDelay x) * 1000000000 ≤ limitNs * hz) ∧
  (∀ hz budget intervals (xs : List RtSlice), lowerHz ≤ hz →
    xs.length ≤ intervals → (xs.map RtSlice.paid).sum ≤ budget →
    (∀ s ∈ xs, RtAccounted t.cycles (rtDelay b) s) →
    (xs.map rtRunCycles).sum * 1000000000 ≤ rtNs (rtChargeBound t b budget intervals) lowerHz * hz)

theorem rtLatencySound (t : RtTimer) (b : RtCost) (lowerHz limitNs : Nat)
    (checked : rtLatencyValid t b lowerHz limitNs = true) :
    RtLatencyFacts t b lowerHz limitNs := by
  simp only [rtLatencyValid, Bool.and_eq_true, decide_eq_true_eq] at checked
  obtain ⟨timer, hzPos, _, separated, within⟩ := checked
  have facts := rtTimerSound t timer
  refine ⟨facts,?_,?_,?_⟩
  · exact fun k a x h => rtBeforeNextEdge k a t.cycles x b h separated
  · intro hz sample x lower phase bounded
    have le := rtDelayBound x b bounded
    have stop : sample + rtDelay x ≤ rtStopCycles t b := by unfold rtStopCycles; omega
    exact Nat.le_trans (rtConservativeNs _ _ _ _ stop hzPos lower)
      (Nat.mul_le_mul_right hz within)
  · intro hz budget intervals xs lower runs amount charged
    have all := rtFragmentBound t.cycles (rtDelay b) xs facts.2.2.2.1 charged
    have le := Nat.add_le_add (Nat.mul_le_mul_right t.cycles amount)
      (Nat.mul_le_mul_right (rtStopCycles t b) runs)
    exact rtConservativeNs _ _ _ _ (Nat.le_trans all le) hzPos lower

theorem rtEpochBound (t : RtTimer) (b : RtCost) (lowerHz limitNs budget intervals boundNs : Nat)
    (proven : RtLatencyFacts t b lowerHz limitNs)
    (checked : rtNs (rtChargeBound t b budget intervals) lowerHz = boundNs)
    (hz : Nat) (xs : List RtSlice) (lower : lowerHz ≤ hz)
    (fragments : xs.length ≤ intervals) (quota : (xs.map RtSlice.paid).sum ≤ budget)
    (accounting : ∀ s ∈ xs, RtAccounted t.cycles (rtDelay b) s) :
    (xs.map rtRunCycles).sum * 1000000000 ≤ boundNs * hz := by
  rw [← checked]
  exact proven.2.2.2 hz budget intervals xs lower fragments quota accounting

#print axioms rtTimerSound
#print axioms rtRoundUp
#print axioms rtDelayBound
#print axioms rtBeforeNextEdge
#print axioms rtConservativeNs
#print axioms rtSliceBound
#print axioms rtFragmentBound
#print axioms rtSubTickExample
#print axioms rtLatencySound
#print axioms rtEpochBound

end SS
