import Std

/-!
Correspondence model for arch/arm/regions.rs and the MPU fill in entry.S.
Offsets are relative to one aligned, validated, non-wrapping MPU region.
No DMA, concurrent writes, instruction semantics or timing are assumed proven.
-/
namespace SS.Ram

structure Span where
  low : Nat
  bytes : Nat

def reserve (top : Nat) (s : Span) : Option Nat :=
  if s.bytes ≥ 512 ∧ s.bytes % 32 = 0 ∧ s.low ≥ 32 ∧ s.low + s.bytes = top then
    some s.low
  else none

def plan : Nat → List Span → Option Nat
  | top, [] => some top
  | top, s :: ss => (reserve top s).bind (fun next => plan next ss)

def hit (lo hi p : Nat) : Nat := if lo ≤ p ∧ p < hi then 1 else 0

/-- Count the stores to a byte from two four-word STMIA groups per block. -/
def stores : Nat → Nat → Nat
  | 0, _ => 0
  | n + 1, p => stores n p + hit (32*n) (32*n+16) p + hit (32*n+16) (32*n+32) p

def fill (lo bytes p : Nat) : Nat :=
  if lo ≤ p then stores (bytes / 32) (p - lo) else 0

def painted : List Span → Nat → Nat
  | [], _ => 0
  | s :: ss, p => fill s.low s.bytes p + painted ss p

theorem blockExact (n p : Nat) : stores n p = if p < 32*n then 1 else 0 := by
  induction n with
  | zero => simp [stores]
  | succ n ih =>
    rw [stores, ih]
    unfold hit
    (repeat' split) <;> omega

theorem fillExact (lo bytes p : Nat) (ha : bytes % 32 = 0) :
    fill lo bytes p = hit lo (lo + bytes) p := by
  unfold fill hit
  rw [blockExact]
  (repeat' split) <;> omega

theorem reserveSpec {top next : Nat} {s : Span} (h : reserve top s = some next) :
    s.bytes ≥ 512 ∧ s.bytes % 32 = 0 ∧ 32 ≤ s.low ∧
    s.low + s.bytes = top ∧ next = s.low := by
  unfold reserve at h
  split at h
  · simp only [Option.some.injEq] at h
    exact ⟨by omega, by omega, by omega, by omega, h.symm⟩
  · contradiction

theorem splitRegion (area bottom top p : Nat) (h : bottom + area = top) :
    hit 0 bottom p + hit bottom top p = hit 0 top p := by
  unfold hit
  (repeat' split) <;> omega

/-- Any accepted stack sequence consumes a gapless suffix. The zeroed prefix
and stack paint together touch every private byte once and never write beyond.
Frame, guard and initial data writes are subsequent, separate operations. -/
theorem wholeRam (ss : List Span) (top base p : Nat) (ha : top % 32 = 0)
    (ok : plan top ss = some base) :
    base % 32 = 0 ∧ base ≤ top ∧
    fill 0 base p + painted ss p = hit 0 top p := by
  induction ss generalizing top with
  | nil =>
    simp only [plan, Option.some.injEq] at ok
    subst top
    simp [painted, ha, fillExact 0 base p ha]
  | cons s ss ih =>
    rw [plan] at ok
    cases step : reserve top s with
    | none => simp [step] at ok
    | some next =>
      simp only [step, Option.bind_some] at ok
      obtain ⟨_, sizeAligned, _, adjacent, eq⟩ := reserveSpec step
      subst next
      obtain ⟨a, b, c⟩ := ih s.low (by omega) ok
      refine ⟨a, by omega, ?_⟩
      rw [painted, fillExact _ _ _ sizeAligned, adjacent]
      have combined := splitRegion s.bytes s.low top p adjacent
      omega

theorem untouchedOutside (ss : List Span) (top base p : Nat)
    (ha : top % 32 = 0) (ok : plan top ss = some base) (outside : top ≤ p) :
    fill 0 base p = 0 ∧ painted ss p = 0 := by
  have := (wholeRam ss top base p ha ok).2.2
  unfold hit at this
  split at this <;> omega

theorem noOldByte (ss : List Span) (top base p : Nat)
    (ha : top % 32 = 0) (ok : plan top ss = some base) (inside : p < top) :
    (fill 0 base p = 1 ∧ painted ss p = 0) ∨ (fill 0 base p = 0 ∧ painted ss p = 1) := by
  have := (wholeRam ss top base p ha ok).2.2
  unfold hit at this
  split at this <;> omega

def replay (file : String) : IO Unit := do
  let mut top := 0
  for line in (← IO.FS.lines file) do
    let [size, lo, bytes] := (line.splitOn " ").filterMap String.toNat?
      | throw (IO.userError "bad RAM trace")
    if size != 0 then top := size
    let old := top
    let outcome := reserve old ⟨lo, bytes⟩
    top := outcome.getD old
    let row := [size, lo, bytes, old, if outcome.isSome then 1 else 0, top]
    IO.println ("RAM " ++ String.intercalate " " (row.map toString))

#print axioms blockExact
#print axioms fillExact
#print axioms reserveSpec
#print axioms splitRegion
#print axioms wholeRam
#print axioms untouchedOutside
#print axioms noOldByte
end SS.Ram

def main (args : List String) : IO Unit := do
  let [file] := args | throw (IO.userError "expected RAM trace file")
  SS.Ram.replay file
