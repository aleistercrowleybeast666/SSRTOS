import Std

/-!
Discrete real-time model for a periodic single-core server.
One application's windows are represented by half-open intervals (lo, hi).
The lower bound certificate tests only ends of windows, 0 and the frame end.
No enumeration proportional to the clock frequency or deadline is required.
-/
namespace SS

abbrev RtWindows := List (Nat × Nat)

def rtValid (frame : Nat) : Nat → RtWindows → Bool
  | _, [] => true
  | prev, (a,b) :: rest =>
    decide (prev ≤ a ∧ a < b ∧ b ≤ frame) && rtValid frame b rest

def rtOpen (t : Nat) : RtWindows → Bool
  | [] => false
  | (a,b) :: rest => decide (a ≤ t ∧ t < b) || rtOpen t rest

def rtPrefix (t : Nat) : RtWindows → Nat
  | [] => 0
  | (a,b) :: rest => min t b - min t a + rtPrefix t rest

theorem rtBeforeWindows (f t lo : Nat) (ws : RtWindows)
    (valid : rtValid f lo ws = true) (early : t < lo) :
    rtOpen t ws = false := by
  induction ws generalizing lo with
  | nil => rfl
  | cons w rest ih =>
    rcases w with ⟨a,b⟩
    simp only [rtValid, Bool.and_eq_true, decide_eq_true_eq] at valid
    have no : ¬ (a ≤ t ∧ t < b) := by omega
    have later := ih b valid.2 (by omega)
    simp [rtOpen, no, later, show t < a by omega]

theorem rtPrefixStep (f t lo : Nat) (ws : RtWindows)
    (valid : rtValid f lo ws = true) :
    rtPrefix (t+1) ws = rtPrefix t ws + (rtOpen t ws).toNat := by
  induction ws generalizing lo with
  | nil => simp [rtPrefix,rtOpen]
  | cons w rest ih =>
    rcases w with ⟨a,b⟩
    simp only [rtValid, Bool.and_eq_true, decide_eq_true_eq] at valid
    have next := ih b valid.2
    simp only [rtPrefix, rtOpen, next]
    by_cases covered : a ≤ t ∧ t < b
    · have later := rtBeforeWindows f t b rest valid.2 covered.2
      rw [decide_eq_true covered, later]
      simp only [Bool.true_or, Bool.toNat_true, Bool.toNat_false]
      omega
    · rw [decide_eq_false covered, Bool.false_or]
      omega

/-- Count two copies of a frame. A constrained deadline can straddle
    the seam, even when the application starts in a gap. -/
def rtDouble (f t : Nat) (ws : RtWindows) :=
  rtPrefix (min f t) ws + rtPrefix (t - f) ws

def rtEligible (f t : Nat) (ws : RtWindows) :=
  rtOpen (if t < f then t else t - f) ws

theorem rtDoubleStep (f t : Nat) (ws : RtWindows) (valid : rtValid f 0 ws = true) :
    rtDouble f (t+1) ws = rtDouble f t ws + (rtEligible f t ws).toNat := by
  unfold rtDouble rtEligible
  by_cases ht : t < f
  · rw [if_pos ht, Nat.min_eq_right ht, Nat.min_eq_right (Nat.le_of_lt ht),
        rtPrefixStep f t 0 ws valid]
    have heq : t + 1 - f = t - f := by omega
    rw [heq]
    omega
  · rw [if_neg ht, Nat.min_eq_left (show f ≤ t+1 by omega), Nat.min_eq_left (by omega : f ≤ t),
        show t + 1 - f = t - f + 1 by omega, rtPrefixStep f (t-f) 0 ws valid]
    omega

def rtSupply (f d p : Nat) (ws : RtWindows) :=
  rtDouble f (p+d) ws - rtDouble f p ws

theorem rtSlide (f d p : Nat) (ws : RtWindows)
    (valid : rtValid f 0 ws = true) (inside : p < f) :
    (rtOpen p ws = true → rtSupply f d (p+1) ws ≤ rtSupply f d p ws) ∧
    (rtOpen p ws = false → rtSupply f d p ws ≤ rtSupply f d (p+1) ws) := by
  have bit : (rtEligible f (p+d) ws).toNat ≤ 1 := by
    cases rtEligible f (p+d) ws <;> decide
  unfold rtSupply
  rw [show p+1+d = p+d+1 by omega, rtDoubleStep f (p+d) ws valid,
      rtDoubleStep f p ws valid]
  have start : rtEligible f p ws = rtOpen p ws := by simp [rtEligible,inside]
  rw [start]
  cases rtOpen p ws <;> simp <;> omega

theorem rtFallingEdge (p : Nat) (ws : RtWindows) (was : rtOpen p ws = true)
    (now : rtOpen (p+1) ws = false) : ∃ a, (a,p+1) ∈ ws := by
  induction ws with
  | nil => simp [rtOpen] at was
  | cons w rest ih =>
    rcases w with ⟨a,b⟩
    simp only [rtOpen, Bool.or_eq_true, decide_eq_true_eq] at was
    simp only [rtOpen, Bool.or_eq_false_iff, decide_eq_false_iff_not] at now
    rcases was with h | h
    · have last : b = p + 1 := by omega
      exact ⟨a, by simp [last]⟩
    · obtain ⟨x,hx⟩ := ih h now.2
      exact ⟨x,List.mem_cons_of_mem _ hx⟩

/-- Numeric checks for the candidate phases. The bound may be conservative. -/
def rtFloor (f d low : Nat) (ws : RtWindows) : Bool :=
  rtValid f 0 ws && decide (0 < d ∧ d ≤ f ∧
    low ≤ rtSupply f d 0 ws ∧ low ≤ rtSupply f d f ws) &&
  ws.all fun w => decide (low ≤ rtSupply f d w.2 ws)

theorem rtOpenRunBound (f d low : Nat) (ws : RtWindows)
    (checked : rtFloor f d low ws = true) (n p : Nat) (length : p + n = f)
    (on : rtOpen p ws = true) : low ≤ rtSupply f d p ws := by
  simp only [rtFloor, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at checked
  induction n generalizing p with
  | zero =>
    have eq : p = f := by omega
    rw [eq]
    exact checked.1.2.2.2.2
  | succ n ih =>
    apply Nat.le_trans _ ((rtSlide f d p ws checked.1.1 (by omega)).1 on)
    cases h : rtOpen (p+1) ws with
    | false =>
      obtain ⟨a,last⟩ := rtFallingEdge p ws on h
      exact checked.2 (a,p+1) last
    | true => exact ih (p+1) (by omega) h

/-- For phases in a gap, sliding backwards cannot increase service. For
    phases in an open run, slide forwards until its exclusive end. -/
theorem rtAllPhases (f d low : Nat) (ws : RtWindows)
    (checked : rtFloor f d low ws = true) (p : Nat) (inside : p ≤ f) :
    low ≤ rtSupply f d p ws := by
  have h := checked
  simp only [rtFloor, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at h
  induction p with
  | zero => exact h.1.2.2.2.1
  | succ p ih =>
    cases cur : rtOpen (p+1) ws with
    | true => exact rtOpenRunBound f d low ws checked (f-(p+1)) (p+1) (by omega) cur
    | false =>
      cases prev : rtOpen p ws with
      | true =>
        obtain ⟨a,last⟩ := rtFallingEdge p ws prev cur
        exact h.2 (a,p+1) last
      | false =>
        exact Nat.le_trans (ih (by omega)) ((rtSlide f d p ws h.1.1 inside).2 prev)

theorem rtExactMinimum (f d low witness : Nat) (ws : RtWindows)
    (checked : rtFloor f d low ws = true)
    (attained : witness < f ∧ rtSupply f d witness ws = low) :
    (∀ phase, phase < f → low ≤ rtSupply f d phase ws) ∧
    (∃ phase, phase < f ∧ rtSupply f d phase ws = low) :=
  ⟨fun phase h => rtAllPhases f d low ws checked phase (Nat.le_of_lt h),
   ⟨witness,attained⟩⟩

/-- The released job may be delayed by blocking, competing tasks, interrupts
    and kernel work. Each slot is assigned once. Idle in an eligible slot
    requires the job already to be complete. -/
inductive RtSlot where
  | outside | job | peer | blocked | irq | os | idle
  deriving DecidableEq

def rtNext (r : Nat) (slot : RtSlot) := if slot = .job then r-1 else r

def rtRun : Nat → List RtSlot → Nat
  | r, [] => r
  | r, s :: ss => rtRun (rtNext r s) ss

def rtOffer : RtSlot → Bool
  | .outside => false
  | _ => true

def rtOffered : List RtSlot → Nat
  | [] => 0
  | s :: ss => (rtOffer s).toNat + rtOffered ss

def RtTrace (f : Nat) (ws : RtWindows) : Nat → Nat → List RtSlot → Prop
  | _, _, [] => True
  | t, r, s :: ss =>
    (rtOffer s) = rtEligible f t ws ∧
    (s = .idle → r = 0) ∧
    RtTrace f ws (t+1) (rtNext r s) ss

theorem rtTraceSupply (f : Nat) (ws : RtWindows) (valid : rtValid f 0 ws = true)
    (t r : Nat) (xs : List RtSlot) (legal : RtTrace f ws t r xs) :
    rtDouble f t ws + rtOffered xs = rtDouble f (t+xs.length) ws := by
  induction xs generalizing t r with
  | nil => simp [rtOffered]
  | cons s ss ih =>
    rw [RtTrace] at legal
    have recStep := ih (t+1) (rtNext r s) legal.2.2
    rw [rtDoubleStep f t ws valid, ← legal.1] at recStep
    rw [rtOffered, List.length_cons, show t + (ss.length+1) = t+1+ss.length by omega]
    omega

theorem rtWorkDecreases (r : Nat) (xs : List RtSlot) : rtRun r xs ≤ r := by
  induction xs generalizing r with
  | nil => exact Nat.le_refl _
  | cons s ss ih =>
    exact Nat.le_trans (ih (rtNext r s)) (by unfold rtNext; split <;> omega)

theorem rtPendingBalance (f : Nat) (ws : RtWindows) (t r : Nat) (xs : List RtSlot)
    (legal : RtTrace f ws t r xs) (pending : 0 < rtRun r xs) :
    rtRun r xs + rtOffered xs =
      r + xs.count .peer + xs.count .blocked + xs.count .irq + xs.count .os := by
  induction xs generalizing t r with
  | nil => simp [rtRun,rtOffered]
  | cons s ss ih =>
    rw [RtTrace] at legal
    rw [rtRun] at pending ⊢
    have small := rtWorkDecreases (rtNext r s) ss
    have tail := ih (t+1) (rtNext r s) legal.2.2 pending
    have idle := legal.2.1
    clear legal
    cases s <;>
      simp [rtNext, rtOffered, List.count_cons, rtOffer] at tail idle pending small ⊢ <;> omega

/-- A conditional guarantee for every trace satisfying the release,
    work-conservation and interference contracts. WCET includes the
    completion call and conservative rounding of partial execution. -/
theorem rtDeadline (f d low cost peers block irq os : Nat) (ws : RtWindows)
    (checked : rtFloor f d low ws = true)
    (fits : cost + peers + block + irq + os ≤ low)
    (phase actual : Nat) (xs : List RtSlot)
    (start : phase < f) (length : xs.length = d)
    (trace : RtTrace f ws phase actual xs)
    (wcet : actual ≤ cost) (interference : xs.count .peer ≤ peers)
    (blocking : xs.count .blocked ≤ block) (interrupts : xs.count .irq ≤ irq)
    (overhead : xs.count .os ≤ os) : rtRun actual xs = 0 := by
  have lower := rtAllPhases f d low ws checked phase (Nat.le_of_lt start)
  unfold rtSupply at lower
  have valid := checked
  simp only [rtFloor, Bool.and_eq_true] at valid
  have amount := rtTraceSupply f ws valid.1.1 phase actual xs trace
  rw [length] at amount
  by_cases done : rtRun actual xs = 0
  · exact done
  · have balance := rtPendingBalance f ws phase actual xs trace (by omega)
    omega

structure RtTask where
  id : Nat
  priority : Nat
  period : Nat
  replenish : Nat
  deadline : Nat
  budget : Nat
  cost : Nat
  deriving DecidableEq

def rtTaskValid (f : Nat) (t : RtTask) : Bool :=
  decide (t.id < 32 ∧ t.priority < 32 ∧ t.period = f ∧ t.replenish = f ∧
    0 < t.deadline ∧ t.deadline ≤ f ∧ 0 < t.cost ∧ t.cost ≤ t.budget ∧ t.budget ≤ f)

def rtPeer (t other : RtTask) :=
  decide (t.id ≠ other.id ∧ other.priority ≤ t.priority)

def rtPeers (t : RtTask) (tasks : List RtTask) :=
  ((tasks.filter (rtPeer t)).map RtTask.cost).sum

def rtFrameLoad (tasks : List RtTask) := (tasks.map RtTask.cost).sum

/-- One release of each task per aligned frame. A prefix of length at
    most one frame can overlap at most two interrupt accounting frames. -/
def rtChecked (f appPeriod appBudget block irq os low witness : Nat)
    (ws : RtWindows) (tasks : List RtTask) (t : RtTask) : Bool :=
  rtFloor f t.deadline low ws &&
  tasks.all (rtTaskValid f) &&
  decide (t ∈ tasks ∧ (tasks.map RtTask.id).Nodup ∧ appPeriod = f ∧
    0 < appBudget ∧ appBudget ≤ appPeriod ∧ rtFrameLoad tasks ≤ appBudget ∧
    t.cost + rtPeers t tasks + block + 2*irq + 2*os ≤ low ∧
    witness < f ∧ rtSupply f t.deadline witness ws = low)

def RtGuarantee (f appPeriod appBudget block irq os low witness : Nat)
    (ws : RtWindows) (tasks : List RtTask) (t : RtTask) : Prop :=
  appPeriod = f ∧ t.period = f ∧ t.replenish = f ∧
  (∀ phase, phase < f → low ≤ rtSupply f t.deadline phase ws) ∧
  (witness < f ∧ rtSupply f t.deadline witness ws = low) ∧
  (∀ own other left : Nat, 0 < left → own + left ≤ t.cost →
    other + t.cost ≤ rtFrameLoad tasks →
    0 < t.budget - own ∧ 0 < appBudget - (own + other)) ∧
  (∀ phase actual xs, phase < f → List.length xs = t.deadline →
    RtTrace f ws phase actual xs → actual ≤ t.cost →
    xs.count .peer ≤ rtPeers t tasks → xs.count .blocked ≤ block →
    xs.count .irq ≤ 2*irq → xs.count .os ≤ 2*os → rtRun actual xs = 0)

theorem rtSound (f appPeriod appBudget block irq os low witness : Nat)
    (ws : RtWindows) (tasks : List RtTask) (t : RtTask)
    (checked : rtChecked f appPeriod appBudget block irq os low witness ws tasks t = true) :
    RtGuarantee f appPeriod appBudget block irq os low witness ws tasks t := by
  simp only [rtChecked, Bool.and_eq_true, decide_eq_true_eq] at checked
  obtain ⟨⟨floor, valid⟩, member, _, period, _, _, load, room, phase, value⟩ := checked
  have task := List.all_eq_true.mp valid t member
  simp only [rtTaskValid, decide_eq_true_eq] at task
  refine ⟨period, task.2.2.1, task.2.2.2.1, ?_, ⟨phase, value⟩, ?_, ?_⟩
  · exact fun p inside => rtAllPhases f t.deadline low ws floor p (Nat.le_of_lt inside)
  · intro own other left pending charged others
    omega
  · exact rtDeadline f t.deadline low t.cost (rtPeers t tasks) block (2*irq) (2*os) ws floor room

def rtGreedy (f : Nat) (ws : RtWindows) : Nat → Nat → List RtSlot
  | _, 0 => []
  | t, n+1 =>
    (if rtEligible f t ws then RtSlot.job else .outside) :: rtGreedy f ws (t+1) n

theorem rtTraceExists (f t n r : Nat) (ws : RtWindows) :
    RtTrace f ws t r (rtGreedy f ws t n) ∧ (rtGreedy f ws t n).length = n := by
  induction n generalizing t r with
  | zero => exact ⟨trivial,rfl⟩
  | succ n ih =>
    rw [rtGreedy, RtTrace, List.length_cons]
    cases h : rtEligible f t ws
    · exact ⟨⟨rfl,by simp,(ih (t+1) (rtNext r .outside)).1⟩, congrArg Nat.succ (ih (t+1) r).2⟩
    · exact ⟨⟨rfl,by simp,(ih (t+1) (rtNext r .job)).1⟩, congrArg Nat.succ (ih (t+1) r).2⟩

theorem rtServiceRequired (r : Nat) (xs : List RtSlot) :
    r ≤ rtRun r xs + rtOffered xs := by
  induction xs generalizing r with
  | nil => simp [rtRun, rtOffered]
  | cons s ss ih =>
    have tail := ih (rtNext r s)
    cases s <;> simp [rtRun, rtNext, rtOffered, rtOffer] at tail ⊢ <;> omega

/-- At a witness phase with too little gross service, even a job running
    alone whenever eligible cannot finish this particular demand. -/
theorem rtShortfallWitness (f d p r : Nat) (ws : RtWindows)
    (valid : rtValid f 0 ws = true) (short : rtSupply f d p ws < r) :
    ∃ xs : List RtSlot, RtTrace f ws p r xs ∧ xs.length = d ∧ 0 < rtRun r xs := by
  obtain ⟨trace, len⟩ := rtTraceExists f p d r ws
  refine ⟨rtGreedy f ws p d, trace, len, ?_⟩
  have service := rtTraceSupply f ws valid p r _ trace
  rw [len] at service
  have required := rtServiceRequired r (rtGreedy f ws p d)
  unfold rtSupply at short
  omega

#print axioms rtBeforeWindows
#print axioms rtPrefixStep
#print axioms rtDoubleStep
#print axioms rtSlide
#print axioms rtFallingEdge
#print axioms rtOpenRunBound
#print axioms rtAllPhases
#print axioms rtExactMinimum
#print axioms rtTraceSupply
#print axioms rtWorkDecreases
#print axioms rtPendingBalance
#print axioms rtDeadline
#print axioms rtSound
#print axioms rtTraceExists
#print axioms rtServiceRequired
#print axioms rtShortfallWitness

end SS
