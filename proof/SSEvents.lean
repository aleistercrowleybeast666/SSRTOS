import Std

/-! Static event links. The pending bits for a post are distinct from the
    previous latched bits. Waiters observe the result only after the pass. -/
namespace SS

structure EvEdge where
  src : Nat
  dst : Nat
  mask : Nat
  bits : Nat
  all : Bool

abbrev EvFlags := Nat → Nat

def evFire (e : EvEdge) (old fresh : Nat) : Nat :=
  if fresh &&& e.mask = 0 then 0
  else if e.all = true ∧ (old ||| fresh) &&& e.mask ≠ e.mask then 0
  else e.bits

def evApply (e : EvEdge) (old ref wave : EvFlags) : EvFlags :=
  fun slot => if slot = e.dst then wave slot ||| evFire e (old e.src) (ref e.src)
              else wave slot

def evRun (old : EvFlags) : List EvEdge → EvFlags → EvFlags
  | [], wave => wave
  | e :: es, wave => evRun old es (evApply e old wave wave)

def evReplay (old ref : EvFlags) : List EvEdge → EvFlags → EvFlags
  | [], wave => wave
  | e :: es, wave => evReplay old ref es (evApply e old ref wave)

def evOrder : List EvEdge → Prop
  | [] => True
  | e :: es => e.src ≠ e.dst ∧ (∀ f ∈ es, e.src ≠ f.dst) ∧ evOrder es

theorem evNoPost (e : EvEdge) (old : Nat) : evFire e old 0 = 0 := by
  simp [evFire]

theorem evIrrelevant (e : EvEdge) (old fresh : Nat)
    (clear : fresh &&& e.mask = 0) : evFire e old fresh = 0 := by
  simp [evFire,clear]

theorem evAny (e : EvEdge) (old fresh : Nat) (mode : e.all = false)
    (hit : fresh &&& e.mask ≠ 0) : evFire e old fresh = e.bits := by
  simp [evFire,mode,hit]

theorem evAll (e : EvEdge) (old fresh : Nat) (mode : e.all = true)
    (hit : fresh &&& e.mask ≠ 0) :
    evFire e old fresh = if (old ||| fresh) &&& e.mask = e.mask then e.bits else 0 := by
  by_cases eq : (old ||| fresh) &&& e.mask = e.mask <;> simp [evFire,mode,eq,hit]

theorem evStill (es : List EvEdge) (n : Nat) (old wave : EvFlags)
    (skip : ∀ e ∈ es, n ≠ e.dst) : evRun old es wave n = wave n := by
  induction es generalizing wave with
  | nil => rfl
  | cons e es ih =>
    rw [evRun, ih _ (fun f h => skip f (by simp [h]))]
    simp [evApply, skip e (by simp)]

theorem evSourcesStable (e : EvEdge) (es : List EvEdge) (old wave : EvFlags)
    (order : evOrder (e :: es)) : evRun old (e :: es) wave e.src = wave e.src := by
  apply evStill
  simp only [evOrder] at order
  intro f hf
  rcases List.mem_cons.mp hf with rfl | h
  · exact order.1
  · exact order.2.1 f h

theorem evSnapshot (es : List EvEdge) (old wave : EvFlags) (order : evOrder es) :
    evRun old es wave = evReplay old (evRun old es wave) es wave := by
  induction es generalizing wave with
  | nil => rfl
  | cons e es ih =>
    have stay := evSourcesStable e es old wave order
    have step : evApply e old (evRun old (e :: es) wave) wave =
                evApply e old wave wave := by
      funext i
      simp [evApply, stay]
    rw [evReplay, step]
    exact ih _ (by simp only [evOrder] at order; exact order.2.2)

theorem evSorted (rank : Nat → Nat) (es : List EvEdge)
    (forward : ∀ e ∈ es, rank e.src < rank e.dst)
    (sorted : es.Pairwise (fun e f => rank e.src ≤ rank f.src)) : evOrder es := by
  induction es with
  | nil => trivial
  | cons e es ih =>
    rw [List.pairwise_cons] at sorted
    rw [evOrder]
    refine ⟨?_, ?_, ih (fun f h => forward f (by simp [h])) sorted.2⟩
    · exact fun eq => (Nat.ne_of_lt (forward e (by simp))) (congrArg rank eq)
    · intro f h eq
      exact (Nat.ne_of_lt (Nat.lt_of_le_of_lt (sorted.1 f h) (forward f (by simp [h])))) (congrArg rank eq)

theorem evMerged (before x y : Nat) :
    before ||| x ||| y = before ||| y ||| x := by
  rw [Nat.or_assoc, Nat.or_comm x y, ← Nat.or_assoc]

theorem evLatched (before newBits : Nat) :
    before ||| newBits ||| newBits = before ||| newBits := by
  simp [Nat.or_assoc]

theorem evRankBound (rank : Nat → Nat) (limit : Nat) (path : Nat → Nat)
    (len : Nat) (inc : ∀ i < len, rank (path i) < rank (path (i+1)))
    (finite : ∀ i, rank (path i) < limit) : len < limit := by
  have growth : ∀ n ≤ len, n ≤ rank (path n) := by
    intro n
    induction n with
    | zero => simp
    | succ n ih =>
      intro h
      have hx := inc n h
      have hy := ih (by omega)
      omega
  exact Nat.lt_of_le_of_lt (growth len (Nat.le_refl len)) (finite len)

theorem evReplayStill (es : List EvEdge) (n : Nat) (old ref wave : EvFlags)
    (skip : ∀ e ∈ es, n ≠ e.dst) : evReplay old ref es wave n = wave n := by
  induction es generalizing wave with
  | nil => rfl
  | cons e es ih =>
    rw [evReplay, ih _ (fun f h => skip f (by simp [h]))]
    simp [evApply, skip e (by simp)]

/-- Reading every edge against the final combined post yields one and only
    one solution. A single forward pass constructs that solution. -/
theorem evUnique (es : List EvEdge) (old wave answer : EvFlags) (order : evOrder es)
    (satisfies : answer = evReplay old answer es wave) : answer = evRun old es wave := by
  induction es generalizing wave with
  | nil => exact satisfies
  | cons e es ih =>
    rw [evOrder] at order
    have stable : answer e.src = wave e.src := by
      calc
        answer e.src = evReplay old answer (e :: es) wave e.src := congrFun satisfies _
        _ = wave e.src := by
          apply evReplayStill
          intro f h
          rcases List.mem_cons.mp h with rfl | hf
          · exact order.1
          · exact order.2.1 f hf
    have step : evApply e old answer wave = evApply e old wave wave := by
      funext i
      simp [evApply,stable]
    rw [evReplay,step] at satisfies
    exact ih _ order.2.2 satisfies

theorem evNoSpontaneous (es : List EvEdge) (old : EvFlags) :
    evRun old es (fun _ => 0) = (fun _ => 0) := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    have quiet : evApply e old (fun _ => 0) (fun _ => 0) = (fun _ => 0) := by
      funext n
      simp [evApply, evNoPost]
    rw [evRun, quiet, ih]

#print axioms evNoPost
#print axioms evIrrelevant
#print axioms evAny
#print axioms evAll
#print axioms evStill
#print axioms evSourcesStable
#print axioms evSnapshot
#print axioms evSorted
#print axioms evMerged
#print axioms evLatched
#print axioms evRankBound
#print axioms evReplayStill
#print axioms evUnique
#print axioms evNoSpontaneous

end SS
