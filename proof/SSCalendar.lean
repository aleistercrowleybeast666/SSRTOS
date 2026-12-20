import Std

/-!
Free-running 32-bit count, delayed/coalesced periodic IRQ, and a fixed
two-application calendar. See kernel/src/wall.rs, kernel/src/time.rs and
arch/arm/runtime.rs. The true elapsed count must fit in the stated interval.
This is not a bound on the latency of a processor or interrupt controller.
-/
namespace SS.Calendar

def modulus : Nat := 4294967296
def limit : Nat := 2147483647

def distance (origin now : Nat) : Nat := (now + modulus - origin) % modulus

structure Wall where
  reference : Nat
  early : Bool := false
  coalesced : Nat := 0
  delay : Nat := 0
  ticks : Nat := 0
  deriving Inhabited

-- 0..4 are the actual catch-up counts. 5, 6, 7 encode invalid period,
-- overrun/ambiguous elapsed count, and a second early arrival.
def status (period delta : Nat) (early : Bool) : Nat :=
  if delta > limit then 6
  else if period = 0 then 5
  else if delta / period > 4 then 6
  else if delta / period = 0 ∧ early then 7
  else delta / period

def settle (w : Wall) (period now : Nat) : Nat × Wall :=
  let delta := distance w.reference now
  let n := status period delta w.early
  if n ≤ 4 then
    (n, { reference := (w.reference + n * period) % modulus
          early := decide (n = 0)
          coalesced := min (modulus - 1) (w.coalesced + (n - 1))
          delay := max w.delay (delta - period)
          ticks := w.ticks + n })
  else (n, w)

theorem sampleExact (r d : Nat) (hr : r < modulus) (hd : d ≤ limit) :
    distance r ((r + d) % modulus) = d := by
  unfold distance modulus
  unfold modulus at hr
  unfold limit at hd
  omega

theorem hiddenTurn (r d : Nat) :
    distance r ((r + d + modulus) % modulus) = distance r ((r + d) % modulus) := by
  rw [Nat.add_mod_right]

theorem accepted (p d : Nat) (early : Bool) (ok : status p d early ≤ 4) :
    0 < p ∧ d ≤ limit ∧ d / p ≤ 4 ∧ status p d early = d / p := by
  unfold status at *
  split <;> simp_all
  split <;> simp_all
  split <;> simp_all
  split at ok <;> simp_all <;> omega

theorem invalidUnchanged (w : Wall) (p now : Nat) (bad : 4 < (settle w p now).1) :
    (settle w p now).2 = w := by
  by_cases ok : status p (distance w.reference now) w.early ≤ 4
  · simp [settle, ok] at bad
    omega
  · simp [settle, ok]

theorem noDoubleEarly (w : Wall) (p now : Nat)
    (prior : w.early = true) (dt : distance w.reference now < p)
    (inRange : distance w.reference now ≤ limit) :
    settle w p now = (7, w) := by
  have hp : p ≠ 0 := by omega
  simp [settle, status, Nat.div_eq_of_lt dt, prior, hp, Nat.not_lt.mpr inRange]

theorem boundedAdvance (p d : Nat) (early : Bool) (ok : status p d early ≤ 4) :
    (status p d early) * p ≤ d ∧ d < (status p d early + 1) * p ∧
    (status p d early) * p ≤ limit := by
  obtain ⟨pos, lim, _, eq⟩ := accepted p d early ok
  rw [eq, Nat.add_mul, Nat.one_mul]
  have h := Nat.div_add_mod d p
  have hr := Nat.mod_lt d pos
  rw [Nat.mul_comm (d / p) p]
  omega

-- The leftover time is retained in the reference, not reset to the ISR sample.
theorem residual (w : Wall) (p d : Nat)
    (word : w.reference < modulus) (short : d ≤ limit)
    (ok : status p d w.early ≤ 4) :
    let now := (w.reference + d) % modulus
    let z := settle w p now
    z.2.ticks = w.ticks + d / p ∧
    distance z.2.reference now = d % p ∧ d % p < p := by
  obtain ⟨pos, _, _, eq⟩ := accepted p d w.early ok
  have h := Nat.div_add_mod d p
  have hl := Nat.mod_lt d pos
  have le : d / p ≤ 4 := eq ▸ ok
  simp only [settle, sampleExact _ _ word short, eq, if_pos le]
  refine ⟨trivial, ?_, hl⟩
  rw [Nat.mul_comm (d / p) p]
  unfold distance modulus
  unfold modulus at word
  unfold limit at short
  omega

-- Advance scheduler boundaries one at a time. This also covers wrap of
-- phase at frame length 1, and more than one intervening frame.
def advance (phase frame : Nat) := if phase + 1 = frame then 0 else phase + 1

def run (frame : Nat) : Nat → Nat → Nat
  | phase, 0 => phase
  | phase, steps + 1 => run frame (advance phase frame) steps

theorem oneStep (phase frame : Nat) (inside : phase < frame) :
    advance phase frame = (phase + 1) % frame := by
  unfold advance
  split
  · rename_i h
    rw [h, Nat.mod_self]
  · exact (Nat.mod_eq_of_lt (by omega)).symm

theorem catchUp (phase frame steps : Nat) (inside : phase < frame) :
    run frame phase steps = (phase + steps) % frame := by
  induction steps generalizing phase with
  | zero => exact (Nat.mod_eq_of_lt inside).symm
  | succ steps ih =>
    have pos : 0 < frame := by omega
    rw [run, oneStep _ _ inside, ih _ (Nat.mod_lt _ pos), Nat.mod_add_mod]
    congr 1
    omega

theorem together (phase frame a b : Nat) (inside : phase < frame) :
    run frame (run frame phase a) b = run frame phase (a + b) := by
  have pos : 0 < frame := by omega
  rw [catchUp _ _ a inside, catchUp _ _ b (Nat.mod_lt _ pos), Nat.mod_add_mod,
      catchUp _ _ (a+b) inside, Nat.add_assoc]

-- Clock and latched interrupt are assumed to be functional. The program
-- re-reads CNT after programming CCR1, clearing SR and enabling DIER.
-- If equality was passed, it software-pends instead of waiting for a wrap.
def late (start elapsed grant : Nat) : Bool :=
  decide (grant ≤ distance start ((start + elapsed) % modulus))

theorem compareRace (start elapsed grant : Nat)
    (word : start < modulus) (span : elapsed ≤ limit)
    (positive : 0 < grant) (bounded : grant ≤ limit) :
    (late start elapsed grant = true ↔ grant ≤ elapsed) ∧
    (late start elapsed grant = false →
      0 < distance ((start + elapsed) % modulus) ((start + grant) % modulus) ∧
      distance ((start + elapsed) % modulus) ((start + grant) % modulus) = grant - elapsed) := by
  constructor
  · simp [late, sampleExact _ _ word span]
  intro armed
  have h : elapsed < grant := by
    simp [late, sampleExact _ _ word span] at armed
    exact armed
  unfold distance modulus
  unfold limit at span bounded
  unfold modulus at word
  omega

-- No usable-service claim without upper limits on time lost at entry,
-- scheduler activity while the partition is live, and interrupt interference.
theorem usableWindow (length entry core irq e c i used : Nat)
    (cover : length ≤ used + entry + core + irq)
    (bounds : entry ≤ e ∧ core ≤ c ∧ irq ≤ i) :
    length - (e + c + i) ≤ used := by omega

-- Two disjoint owners, two idle gaps, a split allocation for owner zero.
def window (t : Nat) : Nat :=
  let phase := t % 11
  if phase < 3 ∨ 9 ≤ phase then 1
  else if 4 ≤ phase ∧ phase < 8 then 2
  else 0

theorem windowsDisjoint (t : Nat) :
    (window t = 1 ↔ t % 11 < 3 ∨ 9 ≤ t % 11) ∧
    (window t = 2 ↔ 4 ≤ t % 11 ∧ t % 11 < 8) ∧
    (window t = 0 ↔ t % 11 = 3 ∨ t % 11 = 8) := by
  simp only [window]
  split
  · omega
  · split <;> omega

theorem framePeriodic (t : Nat) : window (t + 11) = window t := by
  simp only [window, Nat.add_mod_right]

-- A cursor is the cut immediately after all windows which have ended.
-- The constructor checks ordered, nonempty windows. A unit step cannot
-- skip a natural-number edge. Longer steps are checked by next_event.
def cursor (stop : Nat → Nat) (n t k : Nat) : Prop :=
  k ≤ n ∧ ∀ i, i < n → (i < k ↔ stop i ≤ t)

def move (stop : Nat → Nat) (n u k : Nat) : Nat :=
  if k < n ∧ u = stop k then k + 1 else k

theorem frameReset (stop : Nat → Nat) (n : Nat) (positive : ∀ i, i < n → 0 < stop i) :
    cursor stop n 0 0 := by
  refine ⟨Nat.zero_le _, fun i hi => ?_⟩
  have := positive i hi
  omega

theorem unitEdge (stop : Nat → Nat) (n t k : Nat)
    (valid : cursor stop n t k) (live : k < n) : t + 1 ≤ stop k := by
  have := valid.2 k live
  omega

theorem edgeStep (stop : Nat → Nat) (n t k u : Nat)
    (valid : cursor stop n t k)
    (ordered : ∀ i j, i < j → j < n → stop i < stop j)
    (forward : t ≤ u) (edge : k < n → u ≤ stop k) :
    cursor stop n u (move stop n u k) := by
  obtain ⟨bound, cut⟩ := valid
  unfold move
  split
  · rename_i ended
    refine ⟨by omega, fun i hi => ?_⟩
    have old := cut i hi
    by_cases later : k < i
    · have := ordered k i later hi
      omega
    by_cases same : i = k
    · subst i
      omega
    omega
  · rename_i active
    refine ⟨bound, fun i hi => ?_⟩
    have old := cut i hi
    by_cases later : k < i
    · have := ordered k i later hi
      have := edge (by omega)
      omega
    by_cases same : i = k
    · subst i
      have := edge hi
      omega
    omega

theorem indexFits (stop : Nat → Nat) (n t k : Nat)
    (valid : cursor stop n t k) (size : n ≤ 128) : k < 256 := by
  have := valid.1
  omega

theorem activeWindow (start stop : Nat → Nat) (n t k i : Nat)
    (valid : cursor stop n t k)
    (disjoint : ∀ a b, a < b → b < n → stop a ≤ start b)
    (index : i < n) :
    (start i ≤ t ∧ t < stop i) ↔ (i = k ∧ start k ≤ t) := by
  have hi := valid.2 i index
  by_cases later : k < i
  · have first := valid.2 k (by omega)
    have separated := disjoint k i later index
    omega
  by_cases same : i = k
  · subst i
    omega
  omega

#print axioms frameReset
#print axioms unitEdge
#print axioms edgeStep
#print axioms indexFits
#print axioms activeWindow

-- Jobs remain active deliberately, generating deadline and release events
-- with periods 3 and 5. Their deadlines are one tick before each release.
def bits (t : Nat) : Nat :=
  (decide (t % 3 = 0)).toNat + 2 * (decide (t % 5 = 0)).toNat

def item (t : Nat) := t % 11 + 16 * (bits t + 4 * bits (t + 1) + 16 * window t)

def replay (file : String) : IO Unit := do
  let mut w : Wall := default
  for line in (← IO.FS.readFile file).splitOn "\n" do
    if line.isEmpty then continue
    let some [op, p, now] := (line.splitOn " ").mapM String.toNat?
      | throw (IO.userError "bad calendar input")
    let base := w.ticks
    let (code, after) := if op = 0 then (8, { reference := now : Wall })
                         else settle w p now
    w := after
    let count := if code ≤ 4 then code else 0
    let t := w.ticks
    let steps := (List.range 4).map fun i => if i < count then item (base + i + 1) else 0
    let row := [op, p, now, code, w.coalesced, w.delay, t, t % 11, window t, window t,
                min (modulus - 1) ((t + 1) / 3), min (modulus - 1) ((t + 1) / 5)] ++ steps
    IO.println ("CLOCK " ++ String.intercalate " " (row.map toString))

#print axioms sampleExact
#print axioms hiddenTurn
#print axioms accepted
#print axioms invalidUnchanged
#print axioms noDoubleEarly
#print axioms boundedAdvance
#print axioms residual
#print axioms oneStep
#print axioms catchUp
#print axioms together
#print axioms compareRace
#print axioms usableWindow
#print axioms windowsDisjoint
#print axioms framePeriodic

end SS.Calendar

def main (args : List String) : IO Unit := do
  let [file] := args | throw (IO.userError "usage: lean --run SSCalendar.lean input.txt")
  SS.Calendar.replay file
