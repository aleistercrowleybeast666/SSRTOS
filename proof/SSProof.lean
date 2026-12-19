import Std

/-!
SSRTOS mathematical model. This file is checked directly by Lean and is
also the prelude to each generated numeric configuration certificate.
No FFI, machine-code translation or time bound is assumed by these lemmas.
-/
namespace SS

inductive State where
  | dormant | ready | waiting | suspended
  deriving DecidableEq

inductive Op where
  | start | wait | wake | suspend | resume | remove
  deriving DecidableEq

def step : State → Op → Option State
  | .dormant, .start => some .ready
  | .ready, .wait => some .waiting
  | .waiting, .wake => some .ready
  | .ready, .suspend => some .suspended
  | .suspended, .resume => some .ready
  | .dormant, .remove => none
  | _, .remove => some .dormant
  | _, _ => none

theorem readyOrigins (s : State) (op : Op) :
    step s op = some .ready ↔
    (s = .dormant ∧ op = .start) ∨ (s = .waiting ∧ op = .wake) ∨
    (s = .suspended ∧ op = .resume) := by
  cases s <;> cases op <;> decide

theorem onlyReadyCanWait (s : State) (op : Op) :
    step s op = some .waiting ↔ s = .ready ∧ op = .wait := by
  cases s <;> cases op <;> decide

theorem removal (s : State) :
    step s .remove = some .dormant ↔ s ≠ .dormant := by
  cases s <;> decide

abbrev Priority := Fin 32
abbrev Tid := Fin 32

structure ReadyIndex where
  lane : Priority → List Tid
  bit : Priority → Bool

def coherent (q : ReadyIndex) : Prop :=
  ∀ p, q.bit p = true ↔ q.lane p ≠ []

def replaceLane (q : ReadyIndex) (p : Priority) (xs : List Tid) : ReadyIndex where
  lane i := if i = p then xs else q.lane i
  bit i := if i = p then decide (xs ≠ []) else q.bit i

theorem laneUpdate (q : ReadyIndex) (p : Priority) (xs : List Tid)
    (h : coherent q) : coherent (replaceLane q p xs) := by
  intro i
  by_cases e : i = p
  · simp [replaceLane, e]
  · simpa [replaceLane, e] using h i

theorem enqueueBitmap (q : ReadyIndex) (p : Priority) (tid : Tid)
    (h : coherent q) : coherent (replaceLane q p (q.lane p ++ [tid])) ∧
    (replaceLane q p (q.lane p ++ [tid])).bit p = true := by
  exact ⟨laneUpdate q p _ h, by simp [replaceLane]⟩

theorem unlinkBitmap (q : ReadyIndex) (p : Priority) (tid : Tid)
    (h : coherent q) : coherent (replaceLane q p ((q.lane p).erase tid)) := by
  exact laneUpdate q p _ h

structure Thread where
  id : Tid
  state : State
  priority : Priority
  threshold : Priority
  inWindow : Bool
  active : Bool
  complete : Bool
  job : Nat
  app : Nat
  deriving DecidableEq

def eligible (t : Thread) : Bool :=
  t.state == .ready && t.active && t.inWindow && !t.complete && t.job > 0 && t.app > 0

/-- Abstract the bitmap scan as the first eligible entry in lane order. -/
def scan (xs : List Thread) : Option Thread := xs.find? eligible

theorem selectedMember (xs : List Thread) (t : Thread) (h : scan xs = some t) :
    t ∈ xs ∧ eligible t = true := by
  induction xs with
  | nil => simp [scan] at h
  | cons head tail ih =>
    by_cases take : eligible head = true
    · simp [scan, take] at h
      subst t
      exact ⟨List.mem_cons_self, take⟩
    · have later : scan tail = some t := by simpa [scan, take] using h
      exact ⟨List.mem_cons_of_mem _ (ih later).1, (ih later).2⟩

theorem firstPriority (xs : List Thread) (t : Thread)
    (ordered : xs.Pairwise (fun a b => a.priority ≤ b.priority))
    (h : scan xs = some t) :
    ∀ u ∈ xs, eligible u = true → t.priority ≤ u.priority := by
  induction xs with
  | nil => simp [scan] at h
  | cons head tail ih =>
    obtain ⟨before, sorted⟩ := List.pairwise_cons.mp ordered
    intro u member permitted
    rcases List.mem_cons.mp member with rfl | later
    · simp [scan, permitted] at h
      subst t
      exact Nat.le_refl _
    · by_cases take : eligible head = true
      · simp [scan, take] at h
        subst t
        exact before u later
      · have next : scan tail = some t := by simpa [scan, take] using h
        exact ih sorted next u later permitted

/-- Current can only survive the threshold rule when itself still eligible. -/
def dispatch (xs : List Thread) (prev : Option Thread) (rotate : Bool) : Option Thread :=
  match scan xs, prev with
  | none, _ => none
  | some t, none => some t
  | some t, some current =>
    if !rotate && eligible current && decide (min current.threshold.val current.priority.val ≤ t.priority.val)
    then some current else some t

theorem dispatchEligible (xs : List Thread) (prev : Option Thread) (rotate : Bool)
    (t : Thread) (h : dispatch xs prev rotate = some t) : eligible t = true := by
  cases e : scan xs with
  | none => simp [dispatch, e] at h
  | some winner =>
    have legal := (selectedMember xs winner e).2
    cases prev with
    | none =>
      simp [dispatch, e] at h
      subst t
      exact legal
    | some current =>
      unfold dispatch at h
      rw [e] at h
      dsimp only at h
      split at h
      · rename_i kept
        cases h
        exact (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp kept).1).2
      · cases h
        exact legal

theorem dispatchSafe (xs : List Thread) (prev : Option Thread) (rotate : Bool)
    (t : Thread) (h : dispatch xs prev rotate = some t) :
    t.state = .ready ∧ t.active = true ∧ t.inWindow = true ∧ t.complete = false ∧
    0 < t.job ∧ 0 < t.app := by
  have live := dispatchEligible xs prev rotate t h
  simpa [eligible, and_assoc] using live

theorem cannotRunBlocked (xs : List Thread) (prev : Option Thread) (rotate : Bool)
    (t : Thread) (blocked : t.state = .waiting) :
    dispatch xs prev rotate ≠ some t := by
  intro h
  have ready := (dispatchSafe xs prev rotate t h).1
  rw [blocked] at ready
  contradiction

theorem cannotRunExhausted (xs : List Thread) (prev : Option Thread) (rotate : Bool)
    (t : Thread) (exhausted : t.job = 0 ∨ t.app = 0) :
    dispatch xs prev rotate ≠ some t := by
  intro h
  obtain ⟨_, _, _, _, h₁, h₂⟩ := dispatchSafe xs prev rotate t h
  omega

/- Fixed allocation and ownership. -/
def push (cap : Nat) (q : List Nat) (v : Nat) : Option (List Nat) :=
  if q.length < cap then some (q ++ [v]) else none

theorem successfulPushBounded (cap : Nat) (q r : List Nat) (v : Nat)
    (ok : push cap q v = some r) : r.length ≤ cap ∧ r = q ++ [v] := by
  unfold push at ok
  split at ok
  · cases ok
    simp only [List.length_append, List.length_cons, List.length_nil]
    exact ⟨by omega, True.intro⟩
  · contradiction

theorem popBounded (cap : Nat) (x : Nat) (xs : List Nat)
    (h : (x :: xs).length ≤ cap) : xs.length < cap := by
  simp at h
  omega

theorem ringIndex (head used cap : Nat) (h : cap > 0) :
    (head + used) % cap < cap := Nat.mod_lt _ h

theorem boundedReservation (used amount cap : Nat)
    (within : used ≤ cap) (available : amount ≤ cap - used) :
    used + amount ≤ cap := by omega

structure Slot where
  owner : Option Nat
  generation : Nat
  deriving DecidableEq

def allocate (s : Slot) (who : Nat) : Option Slot :=
  if s.owner = none ∧ s.generation < 4294967295 then
    some ⟨some who, s.generation + 1⟩ else none

def release (s : Slot) (who generation : Nat) : Option Slot :=
  if s.owner = some who ∧ s.generation = generation then
    some ⟨none, s.generation⟩ else none

theorem noDoubleAllocation (s t : Slot) (a b : Nat) (ok : allocate s a = some t) :
    t.owner = some a ∧ t.generation ≤ 4294967295 ∧ allocate t b = none := by
  unfold allocate at ok
  split at ok
  · cases ok
    simp [allocate]
    omega
  · contradiction

theorem oldHandleCannotRelease (s t u : Slot) (a b g : Nat)
    (free : release s a g = some t) (again : allocate t b = some u) :
    release u a g = none := by
  unfold release at free
  split at free
  · rename_i held
    cases free
    unfold allocate at again
    split at again
    · cases again
      simp [release, held.2]
    · contradiction
  · contradiction

def inRange (base size addr len : Nat) : Prop :=
  base ≤ addr ∧ 0 < len ∧ len ≤ size ∧ addr - base ≤ size - len

theorem endWithinRegion (base size addr len : Nat) (h : inRange base size addr len) :
    addr + len ≤ base + size := by
  unfold inRange at h
  omega

theorem disjointAccess (base size addr len other : Nat)
    (inside : inRange base size addr len) (separate : base + size ≤ other) :
    addr + len ≤ other := Nat.le_trans (endWithinRegion _ _ _ _ inside) separate

structure Grant where
  owner : Nat
  device : Nat
  rights : List Nat
  first : Nat
  last : Nat

def allowed (gs : List Grant) (a d op lo hi : Nat) : Prop :=
  ∃ g ∈ gs, g.owner = a ∧ g.device = d ∧ op ∈ g.rights ∧
    g.first ≤ lo ∧ lo ≤ hi ∧ hi ≤ g.last

theorem noForeignAuthority (gs : List Grant) (a d op lo hi : Nat)
    (missing : ∀ g ∈ gs, g.owner ≠ a ∨ g.device ≠ d ∨ op ∉ g.rights) :
    ¬allowed gs a d op lo hi := by
  rintro ⟨g, mem, own, dev, right, _⟩
  rcases missing g mem with h | h | h
  · exact h own
  · exact h dev
  · exact h right

theorem deviceScope (gs : List Grant) (a d op lo hi byte : Nat)
    (permitted : allowed gs a d op lo hi) (sub : lo ≤ byte ∧ byte ≤ hi) :
    allowed gs a d op byte byte := by
  obtain ⟨g, mem, own, dev, right, first, _, last⟩ := permitted
  exact ⟨g, mem, own, dev, right, by omega, by omega, by omega⟩

structure Route where
  writer : Nat
  source : Nat
  reader : Nat
  target : Nat

def deliver (r : Route) (caller port recipient input : Nat) (live : Bool) : Bool :=
  live && decide (r.writer = caller ∧ r.source = port ∧ r.reader = recipient ∧ r.target = input)

theorem authorizedRoute (r : Route) (caller port recipient input : Nat) (live : Bool)
    (ok : deliver r caller port recipient input live = true) :
    live = true ∧ r.writer = caller ∧ r.source = port ∧ r.reader = recipient ∧ r.target = input := by
  simpa [deliver] using ok

structure Shared where
  writer : Nat
  value : Nat
  sequence : Nat
  valid : Bool

def commit (s : Shared) (caller value : Nat) : Shared :=
  if caller = s.writer then
    {s with value := value, sequence := (s.sequence + 1) % 4294967296, valid := true}
  else s

theorem singleWriter (s : Shared) (caller value : Nat) (other : caller ≠ s.writer) :
    commit s caller value = s := by simp [commit, other]

theorem freshCommit (s : Shared) (v : Nat) (room : s.sequence < 4294967295) :
    (commit s s.writer v).sequence = s.sequence + 1 ∧
    (commit s s.writer v).value = v ∧ (commit s s.writer v).valid = true := by
  simp [commit, Nat.mod_eq_of_lt (show s.sequence + 1 < 4294967296 by omega)]

theorem sequenceWrap (s : Shared) (v : Nat) (full : s.sequence = 4294967295) :
    (commit s s.writer v).sequence = 0 := by simp [commit, full]

/- Discrete time arithmetic, assuming a finite positive enforced limit. -/
structure Account where
  limit : Nat
  period : Nat
  left : Nat
  remaining : Nat

def wellFormed (a : Account) : Prop :=
  0 < a.limit ∧ a.limit ≤ a.period ∧ 0 < a.left ∧
  a.left ≤ a.period ∧ a.remaining ≤ a.limit

def account (a : Account) (run : Bool) (dt : Nat) : Account :=
  if dt < a.left then
    {a with left := a.left - dt, remaining := a.remaining - (if run then dt else 0)}
  else {a with left := a.period - (dt - a.left) % a.period, remaining := a.limit}

theorem timeInvariant (a : Account) (run : Bool) (dt : Nat)
    (valid : wellFormed a) : wellFormed (account a run dt) := by
  have modulus := Nat.mod_lt (dt - a.left) (show 0 < a.period by unfold wellFormed at valid; omega)
  unfold account
  split <;> simp only [wellFormed] at * <;> omega

theorem consumeExact (a : Account) (dt : Nat) (inside : dt < a.left)
    (fits : dt ≤ a.remaining) :
    (account a true dt).remaining + dt = a.remaining := by
  simp [account, inside, Nat.sub_add_cancel fits]

theorem noEarlyRefill (a : Account) (dt : Nat) (run : Bool)
    (inside : dt < a.left) (empty : a.remaining = 0) :
    (account a run dt).remaining = 0 := by simp [account, inside, empty]

theorem replenishAtBoundary (a : Account) (run : Bool) :
    (account a run a.left).remaining = a.limit ∧
    (account a run a.left).left = a.period := by simp [account]

structure Window where
  owner : Nat
  start : Nat
  length : Nat
  deriving DecidableEq

def occupies (w : Window) (phase : Nat) : Prop :=
  w.start ≤ phase ∧ phase < w.start + w.length

def separated (a b : Window) : Prop := a.start + a.length ≤ b.start

theorem windowExclusion (a b : Window) (t : Nat) (order : separated a b) :
    ¬(occupies a t ∧ occupies b t) := by
  unfold separated at order
  unfold occupies
  omega

theorem uniqueWindow (ws : List Window) (ordered : ws.Pairwise separated)
    (a b : Window) (t : Nat) (ha : a ∈ ws) (hb : b ∈ ws)
    (ra : occupies a t) (rb : occupies b t) : a = b := by
  induction ws with
  | nil => simp at ha
  | cons w rest ih =>
    obtain ⟨before, tail⟩ := List.pairwise_cons.mp ordered
    rcases List.mem_cons.mp ha with rfl | h₁
    · rcases List.mem_cons.mp hb with rfl | h₂
      · rfl
      · exact False.elim (windowExclusion _ _ t (before b h₂) ⟨ra, rb⟩)
    · rcases List.mem_cons.mp hb with rfl | h₂
      · exact False.elim (windowExclusion _ _ t (before a h₁) ⟨rb, ra⟩)
      · exact ih tail h₁ h₂

theorem conditionalService (supply reserve demand actual overhead : Nat)
    (reserved : reserve ≤ supply) (check : demand ≤ supply - reserve)
    (wcet : actual ≤ demand) (irq : overhead ≤ reserve) :
    actual + overhead ≤ supply := by omega

inductive Phase where
  | stopped | starting | running | paused | stopping | faulted
  deriving DecidableEq

inductive Action where
  | start | pause | resume | stop | restart
  deriving DecidableEq

def beginLife (p : Phase) (a : Action) : Option Phase :=
  match p, a with
  | .stopped, .start => some .starting
  | .running, .pause => some .paused
  | .paused, .resume => some .running
  | .running, .stop | .paused, .stop | .faulted, .stop => some .stopping
  | .running, .restart | .paused, .restart | .faulted, .restart => some .stopping
  | _, _ => none

theorem stopNeedsCleanup (p : Phase) (a : Action) (q : Phase)
    (op : a = .stop ∨ a = .restart) (allowed : beginLife p a = some q) :
    q = .stopping := by
  rcases op with rfl | rfl <;> cases p <;> simp [beginLife] at allowed <;> exact allowed.symm

theorem cannotStartFaulted : beginLife .faulted .start = none := rfl

def finishCleanup (p : Phase) (restart isolated : Bool) : Phase :=
  if isolated && p == .stopping then
    if restart then .starting else .stopped
  else .faulted

theorem unsafeRecoveryBlocked (p : Phase) (restart : Bool) :
    finishCleanup p restart false = .faulted := by simp [finishCleanup]

def initialized (p : Phase) (g : Nat) : Option (Phase × Nat) :=
  if p = .starting ∧ g < 4294967295 then some (.running, g + 1) else none

theorem restartRequiresNewGeneration (p : Phase) (g next : Nat)
    (ok : initialized p g = some (.running,next)) :
    p = .starting ∧ next = g + 1 ∧ next ≤ 4294967295 := by
  unfold initialized at ok
  split at ok
  · rename_i safe
    cases ok
    exact ⟨safe.1,rfl,by omega⟩
  · contradiction

theorem boundedRetry (prior allowed : Nat) (limit : allowed < 255)
    (reached : allowed ≤ prior) : ¬ (min (prior+1) 255 ≤ allowed) := by omega

#print axioms readyOrigins
#print axioms onlyReadyCanWait
#print axioms removal
#print axioms laneUpdate
#print axioms enqueueBitmap
#print axioms unlinkBitmap
#print axioms selectedMember
#print axioms firstPriority
#print axioms dispatchEligible
#print axioms dispatchSafe
#print axioms cannotRunBlocked
#print axioms cannotRunExhausted
#print axioms successfulPushBounded
#print axioms popBounded
#print axioms ringIndex
#print axioms boundedReservation
#print axioms noDoubleAllocation
#print axioms oldHandleCannotRelease
#print axioms endWithinRegion
#print axioms disjointAccess
#print axioms noForeignAuthority
#print axioms deviceScope
#print axioms authorizedRoute
#print axioms singleWriter
#print axioms freshCommit
#print axioms sequenceWrap
#print axioms timeInvariant
#print axioms consumeExact
#print axioms noEarlyRefill
#print axioms replenishAtBoundary
#print axioms windowExclusion
#print axioms uniqueWindow
#print axioms conditionalService
#print axioms stopNeedsCleanup
#print axioms cannotStartFaulted
#print axioms unsafeRecoveryBlocked
#print axioms restartRequiresNewGeneration
#print axioms boundedRetry

end SS
