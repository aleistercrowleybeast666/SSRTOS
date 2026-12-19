import Std

/-!
The 32-bit ready and permission words in CoreState::select_allowed.
The model takes post-rotation ready lanes in linked-list traversal order.
The low-bit primitive is specified by the first set bit, not an ISA latency.
-/
namespace SS

abbrev ReadyWord := BitVec 32

def rqBit (i : Nat) : ReadyWord := (1#32) <<< i
def rqPresent (x : ReadyWord) (i : Nat) : Bool := x.getLsbD i
def rqAllowed (x : ReadyWord) (i : Nat) : Bool := (x &&& rqBit i) != 0#32
def rqClear (x : ReadyWord) : ReadyWord := x &&& (x - 1#32)
def rqFirst (x : ReadyWord) : Option Nat := (List.range 32).find? (rqPresent x)

theorem rqOne (i j : Nat) (hj : j < 32) :
    (rqBit i).getLsbD j = true ↔ j = i := by
  simp [rqBit, BitVec.getLsbD_shiftLeft, BitVec.getLsbD_one, hj]
  omega

theorem rqInsertBit (x : ReadyWord) (i j : Nat) (hj : j < 32) :
    rqPresent (x ||| rqBit i) j = true ↔ rqPresent x j = true ∨ j = i := by
  simp only [rqPresent, BitVec.getLsbD_or, Bool.or_eq_true, rqOne i j hj]

theorem rqRemoveBit (x : ReadyWord) (i j : Nat) (hj : j < 32) :
    rqPresent (x &&& ~~~rqBit i) j = true ↔ rqPresent x j = true ∧ j ≠ i := by
  simp only [rqPresent, BitVec.getLsbD_and, BitVec.getLsbD_not, hj,
    decide_true, Bool.true_and, Bool.and_eq_true, Bool.not_eq_true']
  have only := rqOne i j hj
  cases h : (rqBit i).getLsbD j <;> simp_all

theorem rqWordAccess (x : ReadyWord) (i : Nat) :
    rqAllowed x i = true ↔ i < 32 ∧ rqPresent x i = true := by
  simp only [rqAllowed, bne_iff_ne, rqPresent]
  constructor
  · intro h
    apply Classical.byContradiction
    intro missing
    apply h
    apply BitVec.eq_of_getLsbD_eq
    intro j bound
    rw [BitVec.getLsbD_and, BitVec.getLsbD_zero]
    have hbit := rqOne i j bound
    by_cases eq : j = i
    · subst j
      have off : x.getLsbD i = false := Bool.eq_false_iff.mpr (fun bit => missing ⟨bound, bit⟩)
      simp [off]
    · have off : (rqBit i).getLsbD j = false := Bool.eq_false_iff.mpr (mt hbit.mp eq)
      simp [off]
  · rintro ⟨bound, set⟩ zero
    have h := congrArg (fun v : ReadyWord => v.getLsbD i) zero
    simp [set, (rqOne i i bound).mpr rfl] at h

theorem rqCarry (x : ReadyWord) (i : Nat) (h : i ≤ 32) :
    BitVec.carry i x (BitVec.allOnes 32) false = true ↔
    ∃ j, j < i ∧ rqPresent x j = true := by
  induction i with
  | zero => simp
  | succ i ih =>
    have hi : i < 32 := h
    have split : ∀ a b : Bool, Bool.atLeastTwo a true b = (a || b) := by decide
    rw [BitVec.carry_succ, BitVec.getLsbD_allOnes, decide_eq_true hi, split,
        Bool.or_eq_true, ih (by omega)]
    constructor
    · rintro (bit | ⟨j, lt, bit⟩)
      · exact ⟨i, by omega, bit⟩
      · exact ⟨j, by omega, bit⟩
    · rintro ⟨j, lt, bit⟩
      by_cases eq : j = i
      · subst j
        exact Or.inl bit
      · exact Or.inr ⟨j, by omega, bit⟩

theorem rqClearBit (x : ReadyWord) (i : Nat) (h : i < 32) :
    rqPresent (rqClear x) i = true ↔
    rqPresent x i = true ∧ ∃ j, j < i ∧ rqPresent x j = true := by
  have pred : -(1#32) = BitVec.allOnes 32 := by decide
  rw [← rqCarry x i (Nat.le_of_lt h)]
  unfold rqPresent rqClear
  rw [BitVec.getLsbD_and, BitVec.sub_toAdd, pred, BitVec.getLsbD_add h,
      BitVec.getLsbD_allOnes, decide_eq_true h]
  cases x.getLsbD i <;> cases BitVec.carry i x (BitVec.allOnes 32) false <;> decide

theorem rqRange (n : Nat) : (List.range n).Pairwise (· < ·) := by
  induction n with
  | zero => simp
  | succ n ih =>
    rw [List.range_succ, List.pairwise_append]
    exact ⟨ih, by simp, by simp⟩

theorem rqLeastIn (xs : List Nat) (f : Nat → Bool) (p : Nat)
    (order : xs.Pairwise (· < ·)) (first : xs.find? f = some p) :
    ∀ j ∈ xs, f j = true → p ≤ j := by
  induction xs with
  | nil => simp at first
  | cons y ys ih =>
    obtain ⟨earlier, sorted⟩ := List.pairwise_cons.mp order
    intro j mem bit
    rcases List.mem_cons.mp mem with eq | later
    · subst j
      simp [bit] at first
      omega
    · by_cases hit : f y = true
      · simp [hit] at first
        exact first ▸ Nat.le_of_lt (earlier j later)
      · exact ih sorted (by simpa [hit] using first) _ later bit

theorem rqEmpty (x : ReadyWord) :
    rqFirst x = none ↔ x = 0#32 := by
  unfold rqFirst
  rw [List.find?_eq_none]
  constructor
  · intro absent
    apply BitVec.eq_of_getLsbD_eq
    intro i h
    rw [BitVec.getLsbD_zero]
    exact Bool.eq_false_iff.mpr (absent i (List.mem_range.mpr h))
  · rintro rfl
    simp [rqPresent]

theorem rqLowest (x : ReadyWord) (p : Nat) (h : rqFirst x = some p) :
    p < 32 ∧ rqPresent x p = true ∧
    ∀ i, i < 32 → rqPresent x i = true → p ≤ i := by
  unfold rqFirst at h
  exact ⟨List.mem_range.mp (List.mem_of_find?_eq_some h), List.find?_some h,
    fun i bound => rqLeastIn _ _ p (rqRange 32) h i (List.mem_range.mpr bound)⟩

theorem rqPeel (x : ReadyWord) (p i : Nat) (h : rqFirst x = some p) (bound : i < 32) :
    rqPresent (rqClear x) i = true ↔ rqPresent x i = true ∧ p < i := by
  rw [rqClearBit x i bound]
  obtain ⟨_, here, least⟩ := rqLowest x p h
  constructor
  · rintro ⟨set, j, lt, lower⟩
    exact ⟨set, Nat.lt_of_le_of_lt (least j (by omega) lower) lt⟩
  · rintro ⟨set, lt⟩
    exact ⟨set, p, lt, here⟩

def rqLevels (x : ReadyWord) : Nat → List Nat
  | 0 => []
  | n + 1 => match rqFirst x with
    | none => []
    | some p => p :: rqLevels (rqClear x) n

/-- This invariant counts remaining positions, even for a sparse word. -/
def RqFuel (x : ReadyWord) (fuel : Nat) : Prop :=
  ∀ i, i < 32 → rqPresent x i = true → 32 ≤ i + fuel

theorem rqNextFuel (x : ReadyWord) (p n : Nat)
    (first : rqFirst x = some p) (fuel : RqFuel x (n+1)) :
    RqFuel (rqClear x) n := by
  obtain ⟨bound, here, _⟩ := rqLowest x p first
  have cost := fuel p bound here
  intro i hi bit
  have gt := ((rqPeel x p i first hi).mp bit).2
  omega

theorem rqEnumeration (x : ReadyWord) (n : Nat) (fuel : RqFuel x n) :
    (rqLevels x n).Pairwise (· < ·) ∧
    (∀ i, i ∈ rqLevels x n ↔ i < 32 ∧ rqPresent x i = true) := by
  induction n generalizing x with
  | zero =>
    refine ⟨by simp [rqLevels], ?_⟩
    intro i
    simp only [rqLevels, List.not_mem_nil, false_iff]
    rintro ⟨hi, bit⟩
    have := fuel i hi bit
    omega
  | succ n ih =>
    cases first : rqFirst x with
    | none =>
      have nil := (rqEmpty x).mp first
      rw [rqLevels, first]
      simp [nil, rqPresent]
    | some p =>
      obtain ⟨sorted, complete⟩ := ih (rqClear x) (rqNextFuel x p n first fuel)
      obtain ⟨bound, here, least⟩ := rqLowest x p first
      rw [rqLevels, first]
      constructor
      · apply List.pairwise_cons.mpr
        refine ⟨?_, sorted⟩
        intro j member
        obtain ⟨hj, bit⟩ := (complete j).mp member
        exact ((rqPeel x p j first hj).mp bit).2
      · intro i
        rw [List.mem_cons, complete]
        constructor
        · rintro (eq | ⟨hi, bit⟩)
          · subst i
            exact ⟨bound, here⟩
          · exact ⟨hi, ((rqPeel x p i first hi).mp bit).1⟩
        · rintro ⟨hi, bit⟩
          have minP := least i hi bit
          by_cases eq : i = p
          · exact Or.inl eq
          · exact Or.inr ⟨hi, (rqPeel x p i first hi).mpr ⟨bit, by omega⟩⟩

theorem rqAllLevels (x : ReadyWord) :
    (rqLevels x 32).Pairwise (· < ·) ∧
    (∀ i, i ∈ rqLevels x 32 ↔ i < 32 ∧ rqPresent x i = true) := by
  exact rqEnumeration x 32 (by intro i _ _; omega)

abbrev RqLanes := Nat → List Nat

structure RqShape (x : ReadyWord) (lanes : RqLanes) (n : Nat) : Prop where
  size : n ≤ 32
  bit : ∀ p, p < 32 → (rqPresent x p = true ↔ lanes p ≠ [])
  bound : ∀ p, p < 32 → (lanes p).length ≤ n
  member : ∀ p, p < 32 → ∀ t ∈ lanes p, t < n

def rqLine (n : Nat) (mask : ReadyWord) (lanes : RqLanes) (p : Nat) : Option Nat :=
  ((lanes p).take n).find? (rqAllowed mask)

def rqWalk (n : Nat) (mask : ReadyWord) (lanes : RqLanes) :
    List Nat → Option (Nat × Nat)
  | [] => none
  | p :: ps => match rqLine n mask lanes p with
    | none => rqWalk n mask lanes ps
    | some t => some (p,t)

def rqPick (n : Nat) (x mask : ReadyWord) (lanes : RqLanes) :=
  rqWalk n mask lanes (rqLevels x 32)

theorem rqSkipAll (n : Nat) (mask : ReadyWord) (lanes : RqLanes) (ps : List Nat) :
    rqWalk n mask lanes ps = none ↔ ∀ p ∈ ps, rqLine n mask lanes p = none := by
  induction ps with
  | nil => simp [rqWalk]
  | cons i ps ih =>
    cases h : rqLine n mask lanes i <;> simp [rqWalk, h, ih]

theorem rqWalkChoice (n : Nat) (mask : ReadyWord) (lanes : RqLanes)
    (ps : List Nat) (order : ps.Pairwise (· < ·)) (p t : Nat)
    (pick : rqWalk n mask lanes ps = some (p,t)) :
    p ∈ ps ∧ rqLine n mask lanes p = some t ∧
    (∀ i ∈ ps, i < p → rqLine n mask lanes i = none) := by
  induction ps with
  | nil => simp [rqWalk] at pick
  | cons i ps ih =>
    obtain ⟨before, sorted⟩ := List.pairwise_cons.mp order
    cases h : rqLine n mask lanes i with
    | none =>
      have next : rqWalk n mask lanes ps = some (p,t) := by simpa [rqWalk,h] using pick
      obtain ⟨mem, hit, earlier⟩ := ih sorted next
      refine ⟨List.mem_cons_of_mem i mem, hit, ?_⟩
      intro j jm lt
      rcases List.mem_cons.mp jm with eq | later
      · subst j
        exact h
      · exact earlier j later lt
    | some id =>
      simp [rqWalk, h] at pick
      obtain ⟨rfl, rfl⟩ := pick
      refine ⟨List.mem_cons_self, h, ?_⟩
      intro j member lt
      rcases List.mem_cons.mp member with eq | later
      · omega
      · have := before j later
        omega

theorem rqLineExact (n : Nat) (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) (p : Nat) (h : p < 32) :
    rqLine n mask lanes p = (lanes p).find? (rqAllowed mask) := by
  rw [rqLine, List.take_of_length_le (shape.bound p h)]

theorem rqOnWord (n : Nat) (x : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) (p t : Nat) (bound : p < 32) (mem : t ∈ lanes p) :
    p ∈ rqLevels x 32 := by
  apply ((rqAllLevels x).2 p).mpr
  refine ⟨bound, (shape.bit p bound).mpr ?_⟩
  intro nil
  simp [nil] at mem

theorem rqIdle (n : Nat) (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) :
    rqPick n x mask lanes = none ↔
    ∀ p, p < 32 → ∀ t ∈ lanes p, rqPresent mask t ≠ true := by
  rw [rqPick, rqSkipAll]
  constructor
  · intro empty p bound t mem hit
    have no := empty p (rqOnWord n x lanes shape p t bound mem)
    rw [rqLineExact n x mask lanes shape p bound, List.find?_eq_none] at no
    exact no t mem ((rqWordAccess mask t).mpr
      ⟨Nat.lt_of_lt_of_le (shape.member p bound t mem) shape.size, hit⟩)
  · intro allOff p level
    have bound := (((rqAllLevels x).2 p).mp level).1
    rw [rqLineExact n x mask lanes shape p bound, List.find?_eq_none]
    exact fun t mem hit => allOff p bound t mem ((rqWordAccess mask t).mp hit).2

theorem rqPriorityAndFifo (n : Nat) (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) (p t : Nat) (pick : rqPick n x mask lanes = some (p,t)) :
    p < 32 ∧ t < n ∧ t ∈ lanes p ∧ rqPresent mask t = true ∧
    (∃ pre post, lanes p = pre ++ t :: post ∧ ∀ u ∈ pre, rqAllowed mask u = false) ∧
    (∀ q, q < 32 → ∀ u ∈ lanes q, rqPresent mask u = true → p ≤ q) := by
  obtain ⟨level, line, skipped⟩ := rqWalkChoice n mask lanes _ (rqAllLevels x).1 p t pick
  have hp := (((rqAllLevels x).2 p).mp level).1
  rw [rqLineExact n x mask lanes shape p hp] at line
  have member := List.mem_of_find?_eq_some line
  have used := ((rqWordAccess mask t).mp (List.find?_some line)).2
  refine ⟨hp, shape.member p hp t member, member, used, ?_, ?_⟩
  · obtain ⟨_, pre, post, order, before⟩ := List.find?_eq_some_iff_append.mp line
    exact ⟨pre, post, order, fun u mem => by simpa using (before u mem)⟩
  · intro q hq u mem bit
    apply Nat.le_of_not_gt
    intro lt
    have no := skipped q (rqOnWord n x lanes shape q u hq mem) lt
    rw [rqLineExact n x mask lanes shape q hq, List.find?_eq_none] at no
    exact no u mem ((rqWordAccess mask u).mpr
      ⟨Nat.lt_of_lt_of_le (shape.member q hq u mem) shape.size, bit⟩)

/-- Previous (effective priority, tid) is supplied by the runtime. Rotation
    has already moved that member to its lane's tail before rqPick. -/
def rqAdjust (mask : ReadyWord) (prev : Option (Nat × Nat)) (threshold : Nat)
    (rotate : Bool) (candidate : Option (Nat × Nat)) : Option (Nat × Nat) :=
  match candidate, prev with
  | none, _ => none
  | some best, none => some best
  | some best, some old =>
    if !rotate && rqAllowed mask old.2 && decide (min threshold old.1 ≤ best.1)
    then some old else some best

theorem rqAdjustEmpty (mask : ReadyWord) (prev candidate : Option (Nat × Nat))
    (threshold : Nat) (rotate : Bool) :
    rqAdjust mask prev threshold rotate candidate = none ↔ candidate = none := by
  cases candidate <;> cases prev <;> simp [rqAdjust]
  split <;> simp

theorem rqAdjustChoice (mask : ReadyWord) (prev : Option (Nat × Nat))
    (threshold : Nat) (rotate : Bool) (best out : Nat × Nat)
    (h : rqAdjust mask prev threshold rotate (some best) = some out) :
    out = best ∨ (prev = some out ∧ rotate = false ∧
      rqAllowed mask out.2 = true ∧ min threshold out.1 ≤ best.1) := by
  cases prev with
  | none => simp [rqAdjust] at h; exact Or.inl h.symm
  | some old =>
    unfold rqAdjust at h
    dsimp only at h
    split at h
    · rename_i guard
      obtain rfl := Option.some.inj h
      simp at guard
      exact Or.inr ⟨rfl, guard.1.1, guard.1.2, guard.2⟩
    · exact Or.inl (Option.some.inj h).symm

theorem rqRotationPicks (mask : ReadyWord) (prev candidate : Option (Nat × Nat)) (threshold : Nat) :
    rqAdjust mask prev threshold true candidate = candidate := by
  cases prev <;> cases candidate <;> simp [rqAdjust]

theorem rqMaskedPredecessor (mask : ReadyWord) (old : Nat × Nat)
    (threshold : Nat) (rotate : Bool) (candidate : Option (Nat × Nat))
    (off : rqPresent mask old.2 ≠ true) :
    rqAdjust mask (some old) threshold rotate candidate = candidate := by
  have deny : rqAllowed mask old.2 = false := Bool.eq_false_iff.mpr
    (fun bit => off ((rqWordAccess mask old.2).mp bit).2)
  cases candidate <;> simp [rqAdjust, deny]

theorem rqThresholdPreempt (mask : ReadyWord) (old best : Nat × Nat)
    (threshold : Nat) (rotate : Bool) (urgent : best.1 < min threshold old.1) :
    rqAdjust mask (some old) threshold rotate (some best) = some best := by
  simp [rqAdjust, Nat.not_le_of_gt urgent]

theorem rqDispatch (n : Nat) (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) (prev : Option (Nat × Nat)) (threshold : Nat)
    (rotate : Bool) (prior : ∀ i t, prev = some (i,t) → i < 32 ∧ t ∈ lanes i)
    (p t : Nat) (dispatch : rqAdjust mask prev threshold rotate
      (rqPick n x mask lanes) = some (p,t)) :
    p < 32 ∧ t < n ∧ t ∈ lanes p ∧ rqPresent mask t = true := by
  cases pick : rqPick n x mask lanes with
  | none => simp [pick, rqAdjust] at dispatch
  | some best =>
    rw [pick] at dispatch
    rcases rqAdjustChoice mask prev threshold rotate best (p,t) dispatch with same | kept
    · subst best
      obtain ⟨hp, ht, mem, used, _⟩ := rqPriorityAndFifo n x mask lanes shape p t pick
      exact ⟨hp,ht,mem,used⟩
    · obtain ⟨hp, mem⟩ := prior p t kept.1
      exact ⟨hp,shape.member p hp t mem,mem,((rqWordAccess mask t).mp kept.2.2.1).2⟩

/-- Count occupied levels entered and actual thread slots tested. An empty
    word test, pointer lookup at NONE, and the threshold check are separate. -/
def rqProbes (n : Nat) (mask : ReadyWord) (lanes : RqLanes) : List Nat → Nat × Nat
  | [] => (0,0)
  | p :: ps =>
    let xs := (lanes p).take n
    match rqLine n mask lanes p with
    | some _ => (1, min xs.length (xs.findIdx (rqAllowed mask) + 1))
    | none =>
      let rest := rqProbes n mask lanes ps
      (1 + rest.1, xs.length + rest.2)

theorem rqProbeBound (n : Nat) (mask : ReadyWord) (lanes : RqLanes) (ps : List Nat) :
    (rqProbes n mask lanes ps).1 ≤ ps.length ∧
    (rqProbes n mask lanes ps).2 ≤ (ps.flatMap lanes).length := by
  induction ps with
  | nil => simp [rqProbes]
  | cons p ps ih =>
    cases h : rqLine n mask lanes p <;>
      simp only [rqProbes, h, List.length_cons, List.flatMap_cons,
        List.length_append, List.length_take] <;> omega

theorem rqCardinality (xs ys : List Nat) (unique : xs.Nodup)
    (sub : ∀ x ∈ xs, x ∈ ys) : xs.length ≤ ys.length := by
  induction xs generalizing ys with
  | nil => simp
  | cons x xs ih =>
    obtain ⟨fresh, tail⟩ := List.nodup_cons.mp unique
    have inside := sub x List.mem_cons_self
    have below : ∀ y ∈ xs, y ∈ ys.erase x := by
      intro y mem
      have diff : y ≠ x := fun eq => fresh (eq ▸ mem)
      exact (List.mem_erase_of_ne diff).mpr (sub _ (List.mem_cons_of_mem x mem))
    have count := ih _ tail below
    rw [List.length_erase_of_mem inside] at count
    have nonempty : 0 < ys.length := List.length_pos_of_mem inside
    rw [List.length_cons]
    omega

theorem rqOccupied (ps : List Nat) (lanes : RqLanes)
    (active : ∀ p ∈ ps, lanes p ≠ []) : ps.length ≤ (ps.flatMap lanes).length := by
  induction ps with
  | nil => simp
  | cons i ps ih =>
    have nonempty := active i List.mem_cons_self
    have rest := ih (fun p hp => active p (List.mem_cons_of_mem _ hp))
    cases row : lanes i with
    | nil => contradiction
    | cons t ts =>
      rw [List.length_cons, List.flatMap_cons, row, List.length_append, List.length_cons]
      omega

theorem rqLinearCost (n : Nat) (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n)
    (unique : ((rqLevels x 32).flatMap lanes).Nodup) :
    (rqProbes n mask lanes (rqLevels x 32)).1 ≤ n ∧
    (rqProbes n mask lanes (rqLevels x 32)).2 ≤ n := by
  have levels := (rqAllLevels x).2
  obtain ⟨outer, inner⟩ := rqProbeBound n mask lanes (rqLevels x 32)
  have words := rqOccupied (rqLevels x 32) lanes (by
    intro p mem
    obtain ⟨hp, bit⟩ := (levels p).mp mem
    exact (shape.bit p hp).mp bit)
  have slots := rqCardinality _ (List.range n) unique (by
    intro t mem
    obtain ⟨p, present, member⟩ := List.mem_flatMap.mp mem
    exact List.mem_range.mpr (shape.member p (((levels p).mp present).1) t member))
  rw [List.length_range] at slots
  exact ⟨Nat.le_trans outer (Nat.le_trans words slots), Nat.le_trans inner slots⟩

theorem rqCycleEnvelope (n : Nat) (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) (unique : ((rqLevels x 32).flatMap lanes).Nodup)
    (fixed perLevel perThread : Nat) :
    fixed + (rqProbes n mask lanes (rqLevels x 32)).1 * perLevel +
      (rqProbes n mask lanes (rqLevels x 32)).2 * perThread ≤
    fixed + n * (perLevel + perThread) := by
  obtain ⟨levels, slots⟩ := rqLinearCost n x mask lanes shape unique
  rw [Nat.mul_add, ← Nat.add_assoc]
  exact Nat.add_le_add (Nat.add_le_add_left (Nat.mul_le_mul_right _ levels) fixed)
    (Nat.mul_le_mul_right _ slots)

theorem rqDecrementValid (x : ReadyWord) (p : Nat) (first : rqFirst x = some p) :
    x ≠ 0#32 := by
  intro zero
  rw [(rqEmpty x).mpr zero] at first
  contradiction

def rqSetLane (lanes : RqLanes) (p : Nat) (line : List Nat) : RqLanes :=
  fun j => if j = p then line else lanes j

def rqWriteWord (x : ReadyWord) (p : Nat) (line : List Nat) : ReadyWord :=
  if line.isEmpty then x &&& ~~~rqBit p else x ||| rqBit p

theorem rqUpdateShape (n : Nat) (x : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes n) (p : Nat) (line : List Nat)
    (bound : line.length ≤ n) (inside : ∀ t ∈ line, t < n) :
    RqShape (rqWriteWord x p line) (rqSetLane lanes p line) n := by
  refine ⟨shape.size, ?_, ?_, ?_⟩
  · intro j hj
    cases line with
    | nil =>
      simp only [rqWriteWord, List.isEmpty_nil, if_true, rqRemoveBit x p j hj]
      by_cases eq : j = p <;> simp [rqSetLane, eq, shape.bit j hj]
    | cons t ts =>
      simp only [rqWriteWord, List.isEmpty_cons, Bool.false_eq_true, if_false, rqInsertBit x p j hj]
      by_cases eq : j = p <;> simp [rqSetLane, eq, shape.bit j hj]
  · intro j hj
    unfold rqSetLane
    split
    · exact bound
    · exact shape.bound j hj
  · intro j hj
    unfold rqSetLane
    split
    · exact inside
    · exact shape.member j hj

#print axioms rqOne
#print axioms rqInsertBit
#print axioms rqRemoveBit
#print axioms rqWordAccess
#print axioms rqCarry
#print axioms rqClearBit
#print axioms rqRange
#print axioms rqLeastIn
#print axioms rqEmpty
#print axioms rqLowest
#print axioms rqPeel
#print axioms rqNextFuel
#print axioms rqEnumeration
#print axioms rqAllLevels
#print axioms rqSkipAll
#print axioms rqWalkChoice
#print axioms rqLineExact
#print axioms rqOnWord
#print axioms rqIdle
#print axioms rqPriorityAndFifo
#print axioms rqAdjustEmpty
#print axioms rqAdjustChoice
#print axioms rqRotationPicks
#print axioms rqMaskedPredecessor
#print axioms rqThresholdPreempt
#print axioms rqDispatch
#print axioms rqProbeBound
#print axioms rqCardinality
#print axioms rqOccupied
#print axioms rqLinearCost
#print axioms rqCycleEnvelope
#print axioms rqDecrementValid
#print axioms rqUpdateShape

end SS
