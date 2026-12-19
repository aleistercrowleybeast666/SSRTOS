import Std

/-!
Architecture-dependent timing conditions. Interrupt arrivals are expressed
in core cycles. A Cortex-M priority is encoded in the most significant
bits of a byte. Context sizes below refer to one SSRTOS thread stack,
with no security-state switch, vector extension or nested handler on PSP.
Counter reads, interrupt routing and execution costs require a BSP argument.
-/
namespace SS

structure RtIrq where
  cost : Nat
  period : Nat
  jitter : Nat
  carry : Nat

def rtArrivals (x : Nat) (q : RtIrq) :=
  q.carry + (x + q.jitter + q.period - 1) / q.period

def rtWorkload (qs : List RtIrq) (x : Nat) :=
  (qs.map (fun q => rtArrivals x q * q.cost)).sum

theorem rtDivMonotone (a b d : Nat) (le : a ≤ b) : a/d ≤ b/d := by
  by_cases zero : d = 0
  · simp [zero]
  · exact (Nat.le_div_iff_mul_le (by omega)).mpr
      (Nat.le_trans (Nat.div_mul_le_self a d) le)

theorem rtArrivalMonotone (q : RtIrq) (x y : Nat) (le : x ≤ y) :
    rtArrivals x q ≤ rtArrivals y q := by
  unfold rtArrivals
  exact Nat.add_le_add_left (rtDivMonotone _ _ _ (by omega)) _

theorem rtWorkloadMonotone (qs : List RtIrq) (x y : Nat) (le : x ≤ y) :
    rtWorkload qs x ≤ rtWorkload qs y := by
  induction qs with
  | nil => simp [rtWorkload]
  | cons q qs ih =>
    simp only [rtWorkload, List.map_cons, List.sum_cons] at ih ⊢
    exact Nat.add_le_add (Nat.mul_le_mul_right _ (rtArrivalMonotone q x y le)) ih

/-- A trace extends the current response only by interference admitted
    over the previous busy interval. The zero-step trace starts at base. -/
inductive RtBusy (qs : List RtIrq) (base : Nat) : Nat → Prop where
  | start : RtBusy qs base base
  | more {x w} : RtBusy qs base x → w ≤ rtWorkload qs x → RtBusy qs base (base+w)

theorem rtBusyBound (qs : List RtIrq) (base budget : Nat)
    (fits : rtWorkload qs (base+budget) ≤ budget)
    (t : Nat) (trace : RtBusy qs base t) : t ≤ base + budget := by
  induction trace with
  | start => omega
  | more prev admitted ih =>
    exact Nat.add_le_add_left (Nat.le_trans admitted
      (Nat.le_trans (rtWorkloadMonotone qs _ _ ih) fits)) _

theorem rtLeastFixed (qs : List RtIrq) (base limit : Nat)
    (fits : base + rtWorkload qs limit ≤ limit) :
    ∃ z, RtBusy qs base z ∧ z = base + rtWorkload qs z ∧ z ≤ limit ∧
      (∀ y, base + rtWorkload qs y ≤ y → z ≤ y) := by
  have step : ∀ n x, limit - x ≤ n → RtBusy qs base x → x ≤ limit →
      x ≤ base + rtWorkload qs x → (∀ y, base + rtWorkload qs y ≤ y → x ≤ y) →
      ∃ z, RtBusy qs base z ∧ z = base + rtWorkload qs z ∧ z ≤ limit ∧
        (∀ y, base + rtWorkload qs y ≤ y → z ≤ y) := by
    intro n
    induction n with
    | zero =>
      intro x dist busy small le least
      have ex : x = limit := by omega
      subst x
      exact ⟨limit,busy,by omega,Nat.le_refl _,least⟩
    | succ n ih =>
      intro x dist busy small le least
      by_cases eq : x = base + rtWorkload qs x
      · exact ⟨x,busy,eq,small,least⟩
      · apply ih (base + rtWorkload qs x) (by omega) (.more busy (Nat.le_refl _))
        · exact Nat.le_trans (Nat.add_le_add_left (rtWorkloadMonotone qs _ _ small) _) fits
        · exact Nat.add_le_add_left (rtWorkloadMonotone qs _ _ le) _
        · intro y yn
          exact Nat.le_trans (Nat.add_le_add_left (rtWorkloadMonotone qs _ _ (least y yn)) _) yn
  exact step limit base (by omega) .start (by omega) (by omega) (by intros; omega)

def rtIrqValid (qs : List RtIrq) (base budget bound : Nat) : Bool :=
  qs.all (fun q => decide (0 < q.period ∧ 0 < q.cost)) &&
  decide (0 < base ∧ base ≤ bound ∧ bound ≤ base+budget ∧
    base + rtWorkload qs bound = bound ∧ rtWorkload qs (base+budget) ≤ budget)

def RtIrqFacts (qs : List RtIrq) (base budget bound : Nat) : Prop :=
  (∀ t, RtBusy qs base t → t ≤ bound ∧ t ≤ base+budget) ∧
  (∃ z, RtBusy qs base z ∧ z = base + rtWorkload qs z ∧ z ≤ bound ∧
    (∀ y, base + rtWorkload qs y ≤ y → z ≤ y))

theorem rtIrqSound (qs : List RtIrq) (base budget bound : Nat)
    (ok : rtIrqValid qs base budget bound = true) : RtIrqFacts qs base budget bound := by
  simp only [rtIrqValid, Bool.and_eq_true, decide_eq_true_eq] at ok
  obtain ⟨_,_,lower,_,eq,fit⟩ := ok
  refine ⟨?_,rtLeastFixed qs base bound (by omega)⟩
  intro t tr
  have lt := rtBusyBound qs base (bound-base) (by rw [Nat.add_sub_of_le lower]; omega) t tr
  exact ⟨by omega,rtBusyBound qs base budget fit t tr⟩

/-- Integer model of wrapping_sub interpreted as non-negative i32.
    Exactly half a range is ambiguous and excluded. -/
def rtDelta32 (now due : Nat) :=
  if due ≤ now then now - due else now + 4294967296 - due

theorem rtWrapForward (now due d : Nat)
    (nr : now < 4294967296) (dr : due < 4294967296)
    (dist : d < 2147483648) (link : now = due+d ∨ now+4294967296 = due+d) :
    rtDelta32 now due = d ∧ rtDelta32 now due < 2147483648 := by
  unfold rtDelta32
  split <;> omega

theorem rtWrapFuture (now due d : Nat)
    (nr : now < 4294967296) (dr : due < 4294967296)
    (dist : 0 < d ∧ d < 2147483648) (link : due = now+d ∨ due+4294967296 = now+d) :
    rtDelta32 now due = 4294967296 - d ∧ 2147483648 < rtDelta32 now due := by
  unfold rtDelta32
  split <;> omega

/-- Only the effective high, preempt-priority bits contribute to nesting.
    Subpriority bits can order ties but cannot rescue a failed separation. -/
def rtPriority (bits raw : Nat) := raw / (2 ^ (8-bits))

structure RtMContext where
  implemented : Nat
  preempt : Nat
  fp : Bool
  stack : Nat
  reserve : Nat
  used : Nat

def rtContextBytes (fp : Bool) (padding : Nat) :=
  (if fp then 104 + 100 else 32 + 36) + padding * 4

def rtMValid (m : RtMContext) : Bool :=
  decide (2 ≤ m.preempt ∧ m.preempt ≤ m.implemented ∧ m.implemented ≤ 8 ∧
    rtPriority m.preempt 64 < rtPriority m.preempt 128 ∧
    rtPriority m.preempt 128 < rtPriority m.preempt 255 ∧
    m.reserve + m.used + rtContextBytes m.fp 1 ≤ m.stack ∧ m.stack < 4294967296)

def RtMFacts (m : RtMContext) : Prop :=
  rtPriority m.preempt 64 < rtPriority m.preempt 128 ∧
  rtPriority m.preempt 128 < rtPriority m.preempt 255 ∧
  (∀ raw, raw < 256 → rtPriority m.preempt raw ≤ rtPriority m.preempt 255) ∧
  (∀ low high used pad fp, low + m.stack = high → high < 4294967296 →
    used ≤ m.used → pad ≤ 1 → (fp = true → m.fp = true) →
    low + m.reserve ≤ high - used - rtContextBytes fp pad ∧
    high - used - rtContextBytes fp pad + rtContextBytes fp pad + used = high)

theorem rtMSound (m : RtMContext) (ok : rtMValid m = true) : RtMFacts m := by
  simp only [rtMValid, decide_eq_true_eq] at ok
  obtain ⟨_,_,_,svc,tick,capacity,_⟩ := ok
  refine ⟨svc,tick,fun raw fit => rtDivMonotone _ _ _ (by omega),?_⟩
  intro low high used pad fp size address usage padding ext
  have fits : rtContextBytes fp pad ≤ rtContextBytes m.fp 1 := by
    cases fp <;> cases h : m.fp <;> simp [rtContextBytes, h] at ext ⊢ <;> omega
  omega

/-- Absolute deadlines are anchored to the old compare. An early stale
    request must be ignored. Work through the write and visibility delay
    must finish strictly before the next compare. No counter wrap here. -/
def rtCompareNext (due period now : Nat) :=
  if now < due then due else due + period

theorem rtSpuriousIgnored (due period now : Nat) (early : now < due) :
    rtCompareNext due period now = due := by simp [rtCompareNext,early]

theorem rtCompareStep (first k period now lag : Nat)
    (reached : first + k * period ≤ now)
    (bounded : now ≤ first + k * period + lag) (onTime : lag < period) :
    rtCompareNext (first + k * period) period now = first + (k+1)*period ∧
    now < first + (k+1)*period := by
  rw [Nat.add_mul,Nat.one_mul]
  unfold rtCompareNext
  split <;> omega

def rtDeadlineAfter (first period : Nat) : List Nat → Nat
  | [] => first
  | x :: xs => rtDeadlineAfter (rtCompareNext first period x) period xs

def rtDueCount (first period : Nat) : List Nat → Nat
  | [] => 0
  | x :: xs => (if x < first then 0 else 1) +
      rtDueCount (rtCompareNext first period x) period xs

theorem rtCompareNoDrift (first period : Nat) (xs : List Nat) :
    rtDeadlineAfter first period xs = first + rtDueCount first period xs * period := by
  induction xs generalizing first with
  | nil => simp [rtDeadlineAfter, rtDueCount]
  | cons x xs ih =>
    simp only [rtDeadlineAfter, rtDueCount, ih, Nat.add_mul]
    by_cases early : x < first <;> simp [rtCompareNext,early,Nat.add_assoc]

def rtCounterValid (counts cycles lag window width : Nat) : Bool :=
  decide (0 < counts ∧ 0 < cycles ∧ 0 < window ∧ 0 < width ∧ width ≤ 64 ∧
    (window+1) * counts < 2^width ∧ lag < cycles)

def RtCounterFacts (counts cycles lag window width : Nat) : Prop :=
  (∀ k t, k ≤ window → t ≤ k*counts + lag*counts/cycles →
    t < (k+1)*counts ∧ (k+1)*counts < 2^width) ∧
  (∀ first k now, first + k*counts ≤ now → now ≤ first+k*counts+lag*counts/cycles →
    rtCompareNext (first + k*counts) counts now = first + (k+1)*counts ∧
    now < first + (k+1)*counts)

theorem rtCounterSound (counts cycles lag window width : Nat)
    (ok : rtCounterValid counts cycles lag window width = true) :
    RtCounterFacts counts cycles lag window width := by
  simp only [rtCounterValid,decide_eq_true_eq] at ok
  obtain ⟨positive,period,_,_,_,range,fit⟩ := ok
  have margin : lag*counts/cycles < counts := by
    apply (Nat.div_lt_iff_lt_mul period).mpr
    rw [Nat.mul_comm counts]
    exact Nat.mul_lt_mul_of_pos_right fit positive
  refine ⟨?_,fun first k now h l => rtCompareStep _ _ _ _ _ h l margin⟩
  intro k t horizon late
  refine ⟨?_,Nat.lt_of_le_of_lt (Nat.mul_le_mul_right counts
    (show k+1 ≤ window+1 by omega)) range⟩
  rw [Nat.add_mul,Nat.one_mul]
  omega

/-- With a stable high half and a numerically increasing counter, the
    high-low-high scheme takes the middle value with the sampled high word. -/
theorem rtStableHighRead (first middle last : Nat)
    (ordered : first ≤ middle ∧ middle ≤ last)
    (same : first / 4294967296 = last / 4294967296) :
    (first / 4294967296) * 4294967296 + middle % 4294967296 = middle := by
  have low := rtDivMonotone _ _ 4294967296 ordered.1
  have high := rtDivMonotone _ _ 4294967296 ordered.2
  have equal : first / 4294967296 = middle / 4294967296 := by omega
  rw [equal, Nat.mul_comm, Nat.add_comm]
  exact Nat.mod_add_div _ _

def rtJoin32 (hi lo : Nat) := hi * 4294967296 + lo

/-- Ordered, little-endian RV32 mtimecmp update. Intermediates cannot be
    earlier than both the previous and the requested deadline. -/
theorem rtSplitCompare (oldHi oldLo newHi newLo : Nat)
    (old : oldLo < 4294967296) (new : newLo < 4294967296) :
    rtJoin32 oldHi oldLo ≤ rtJoin32 oldHi 4294967295 ∧
    rtJoin32 newHi newLo ≤ rtJoin32 newHi 4294967295 ∧
    (∀ t, t < rtJoin32 oldHi oldLo → t < rtJoin32 newHi newLo →
      t < rtJoin32 oldHi 4294967295 ∧ t < rtJoin32 newHi 4294967295) := by
  unfold rtJoin32
  constructor
  · omega
  constructor
  · omega
  intro t p q
  omega

inductive RtSpaced (period limit : Nat) : Nat → List Nat → Prop where
  | nil {start} : RtSpaced period limit start []
  | next {start t xs} : start ≤ t → t < limit → RtSpaced period limit (t+period) xs →
      RtSpaced period limit start (t :: xs)

theorem rtSpacedLast (period limit start : Nat) (xs : List Nat)
    (trace : RtSpaced period limit start xs) :
    xs = [] ∨ start + xs.length * period < limit + period := by
  induction trace with
  | nil => exact Or.inl rfl
  | @next start t xs ordered upper tail ih =>
    right
    rw [List.length_cons, Nat.add_mul, Nat.one_mul]
    rcases ih with empty | earlier
    · simp [empty]
      omega
    · omega

theorem rtSpacedCount (q : RtIrq) (x : Nat) (xs : List Nat)
    (positive : 0 < q.period) (trace : RtSpaced q.period (x+q.jitter) 0 xs) :
    q.carry + xs.length ≤ rtArrivals x q := by
  refine Nat.add_le_add_left ((Nat.le_div_iff_mul_le positive).mpr ?_) _
  rcases rtSpacedLast _ _ _ _ trace with none | bound
  · simp [none]
  omega

/-- A GIC timer interrupt can pass the priority mask and preempt a
    specified ordinary running priority after grouping. Other sources
    at or above the timer's group must be bounded as interference. -/
def rtGicValid (bits timer ordinary pmr : Nat) : Bool :=
  decide (0 < bits ∧ bits ≤ 8 ∧ timer < pmr ∧ pmr ≤ 255 ∧ ordinary ≤ 255 ∧
    rtPriority bits timer < rtPriority bits ordinary)

theorem rtGicSound (bits timer ordinary pmr : Nat)
    (ok : rtGicValid bits timer ordinary pmr = true) :
    timer < pmr ∧ (∀ running, ordinary ≤ running → running ≤ 255 →
       rtPriority bits timer < rtPriority bits running) := by
  simp only [rtGicValid, decide_eq_true_eq] at ok
  exact ⟨ok.2.2.1,fun _ h _ => Nat.lt_of_lt_of_le ok.2.2.2.2.2
    (rtDivMonotone _ _ _ h)⟩

def rtIterateBusy (qs : List RtIrq) (base : Nat) : Nat → Nat
  | 0 => base
  | n+1 => base + rtWorkload qs (rtIterateBusy qs base n)

theorem rtIterateLeast (qs : List RtIrq) (base n y : Nat)
    (upper : base + rtWorkload qs y ≤ y) : rtIterateBusy qs base n ≤ y := by
  induction n with
  | zero => simp [rtIterateBusy]; omega
  | succ n ih =>
    exact Nat.le_trans (Nat.add_le_add_left (rtWorkloadMonotone qs _ _ ih) _) upper

theorem rtIrqExact (qs : List RtIrq) (base budget bound n : Nat)
    (ok : rtIrqValid qs base budget bound = true)
    (steps : rtIterateBusy qs base n = bound) :
    RtIrqFacts qs base budget bound ∧ RtBusy qs base bound ∧
    (∀ y, base + rtWorkload qs y ≤ y → bound ≤ y) := by
  have least : ∀ y, base + rtWorkload qs y ≤ y → bound ≤ y := by
    intro y upper
    exact steps ▸ rtIterateLeast qs base n y upper
  have facts := rtIrqSound qs base budget bound ok
  obtain ⟨z,trace,fixed,small,_⟩ := facts.2
  have big := least z (Nat.le_of_eq fixed.symm)
  have ze : z = bound := by omega
  exact ⟨facts,ze ▸ trace,least⟩

/-- Each interrupt source supplies arrivals within a jitter-extended
    interval and a total service time including at most its carry-in jobs. -/
inductive RtInterference (x : Nat) : List RtIrq → Nat → Prop where
  | empty : RtInterference x [] 0
  | add {q : RtIrq} {qs stamps duration more} :
      0 < q.period → RtSpaced q.period (x+q.jitter) 0 stamps →
      duration ≤ (q.carry+stamps.length)*q.cost → RtInterference x qs more →
      RtInterference x (q::qs) (duration+more)

theorem rtInterferenceBound (x : Nat) (qs : List RtIrq) (w : Nat)
    (actual : RtInterference x qs w) : w ≤ rtWorkload qs x := by
  induction actual with
  | empty => simp [rtWorkload]
  | add positive stamps cost _ ih =>
    exact Nat.add_le_add (Nat.le_trans cost
      (Nat.mul_le_mul_right _ (rtSpacedCount _ _ _ positive stamps))) ih

/-- The arrival and service assumptions must hold at each extension of
    the busy interval. Non-interrupt work can use less than its bound. -/
inductive RtResponse (qs : List RtIrq) (base : Nat) : Nat → Prop where
  | initial {actual} : actual ≤ base → RtResponse qs base actual
  | extend {x work actual} : RtResponse qs base x → RtInterference x qs work →
      actual ≤ base → RtResponse qs base (actual+work)

theorem rtResponseBound (qs : List RtIrq) (base bound : Nat)
    (fixed : base + rtWorkload qs bound = bound)
    (r : Nat) (trace : RtResponse qs base r) : r ≤ bound := by
  induction trace with
  | initial upper => omega
  | extend _ irq actual ih =>
    have w := Nat.le_trans (rtInterferenceBound _ _ _ irq) (rtWorkloadMonotone qs _ _ ih)
    exact Nat.le_trans (Nat.add_le_add actual w) (Nat.le_of_eq fixed)

def RtResponseFacts (qs : List RtIrq) (base budget period lower ns : Nat) : Prop :=
  ∀ r phase hz, RtResponse qs base r → phase < period → lower ≤ hz →
    r ≤ base+budget ∧ r < period ∧ (phase + r)*1000000000 ≤ ns * hz

theorem rtResponseSound (qs : List RtIrq) (base budget bound period lower ns : Nat)
    (facts : RtIrqFacts qs base budget bound) (reached : RtBusy qs base bound)
    (ok : decide (0 < lower ∧ bound < period ∧
      (period-1+bound)*1000000000 ≤ ns*lower ∧
      base + rtWorkload qs bound = bound) = true) :
    RtResponseFacts qs base budget period lower ns := by
  simp only [decide_eq_true_eq] at ok
  obtain ⟨_,fit,round,fixed⟩ := ok
  intro r phase hz tr p h
  have maxR := rtResponseBound qs base bound fixed r tr
  have envelope := (facts.1 bound reached).2
  exact ⟨by omega,by omega,Nat.le_trans (Nat.mul_le_mul_right _
    (show phase + r ≤ period-1+bound by omega))
    (Nat.le_trans round (Nat.mul_le_mul_left _ h))⟩


#print axioms rtDivMonotone
#print axioms rtArrivalMonotone
#print axioms rtWorkloadMonotone
#print axioms rtBusyBound
#print axioms rtLeastFixed
#print axioms rtIrqSound
#print axioms rtWrapForward
#print axioms rtWrapFuture
#print axioms rtMSound
#print axioms rtSpuriousIgnored
#print axioms rtCompareStep
#print axioms rtCompareNoDrift
#print axioms rtCounterSound
#print axioms rtStableHighRead
#print axioms rtSplitCompare
#print axioms rtSpacedLast
#print axioms rtSpacedCount
#print axioms rtGicSound
#print axioms rtIterateLeast
#print axioms rtIrqExact
#print axioms rtInterferenceBound
#print axioms rtResponseBound
#print axioms rtResponseSound

end SS
