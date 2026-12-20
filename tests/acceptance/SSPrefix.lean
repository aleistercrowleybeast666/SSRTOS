/- Cost algebra for finite, normal paths through the projected ARM exception prefixes.
   Steps describe nonempty basic blocks. Byte counts are absolute depths below the
   MSP at entry, not hardware exception frames. No instruction semantics here. -/
namespace SS.Prefix

structure Count where
  slots : Nat
  accesses : Nat
  depth : Nat

def append (a b : Count) : Count :=
  ⟨a.slots + b.slots, a.accesses + b.accesses, max a.depth b.depth⟩

def within (a b : Count) : Prop :=
  a.slots ≤ b.slots ∧ a.accesses ≤ b.accesses ∧ a.depth ≤ b.depth

structure Edge where
  src : Count
  cost : Count
  dst : Count

def valid (e : Edge) : Bool :=
  decide (0 < e.cost.slots ∧
    e.cost.slots + e.dst.slots ≤ e.src.slots ∧
    e.cost.accesses + e.dst.accesses ≤ e.src.accesses ∧
    max e.cost.depth e.dst.depth ≤ e.src.depth)

inductive Path (graph : List Edge) : Count → Count → Prop where
  | stop (u : Count) : Path graph u ⟨0, 0, 0⟩
  | step (e : Edge) (tail : Count) (mem : e ∈ graph) (next : Path graph e.dst tail) :
      Path graph e.src (append e.cost tail)

theorem descent {graph : List Edge} (cert : graph.all valid = true)
    {e : Edge} (mem : e ∈ graph) : e.dst.slots < e.src.slots := by
  have h := (List.all_eq_true.mp cert) e mem
  simp only [valid, decide_eq_true_eq] at h
  omega

theorem bound {graph : List Edge} (cert : graph.all valid = true)
    {start actual : Count} (walk : Path graph start actual) : within actual start := by
  induction walk with
  | stop u => simp [within]
  | step e tail mem _ ih =>
    have h := (List.all_eq_true.mp cert) e mem
    simp only [valid, decide_eq_true_eq] at h
    simp only [within, append] at ih ⊢
    omega

/-- A cycle cost is conditional on separately justified per-slot and per-access
    charges, plus costs outside this prefix. The model supplies no such numbers. -/
theorem conditional {graph : List Edge} (cert : graph.all valid = true)
    {start actual : Count} (walk : Path graph start actual)
    (slot access outside elapsed : Nat)
    (env : elapsed ≤ outside + actual.slots * slot + actual.accesses * access) :
    elapsed ≤ outside + start.slots * slot + start.accesses * access := by
  obtain ⟨a, b, _⟩ := bound cert walk
  exact Nat.le_trans env (Nat.add_le_add (Nat.add_le_add_left (Nat.mul_le_mul_right slot a) outside)
    (Nat.mul_le_mul_right access b))

#print axioms descent
#print axioms bound
#print axioms conditional

end SS.Prefix
