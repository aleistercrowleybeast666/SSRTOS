import Std

/-!
Finite periodic budgets measured in CPU counts. Compare `Meter.charge`
and `Meter.tick`. Each sample belongs to exactly one thread and one app.
Within an accounting interval the unit is fixed, samples are serialized
and no replenishment occurs. The platform must guarantee these assumptions
and bound real dispatch delay separately. No instruction or hardware proof.
-/
namespace SS.Meter

structure Account where
  remaining : Nat
  left : Nat
  carry : Nat := 0
  counts : Nat := 0
  peak : Nat := 0
  intervals : Nat := 0
  used : Nat := 0
  exhaustions : Nat := 0

def wordMax : Nat := 4294967295
def maxInterval : Nat := 2147483647
def cap : Nat := 18446744073709551615

def available (u : Nat) (a : Account) := a.remaining * u - a.carry

def charge (u : Nat) (a : Account) (elapsed : Nat) : Account :=
  let total := a.carry + elapsed
  let remaining := a.remaining - total / u
  { a with
    remaining
    carry := total % u
    counts := min cap (a.counts + elapsed)
    peak := max a.peak (elapsed - available u a)
    intervals := min wordMax (a.intervals + 1)
    used := min cap (a.used + total / u)
    exhaustions := if a.remaining > 0 ∧ remaining = 0 then
      min wordMax (a.exhaustions + 1) else a.exhaustions }

def tick (budget period : Nat) (a : Account) : Account :=
  if a.left = 1 then
    { a with remaining := budget, left := period, carry := 0 }
  else { a with left := a.left - 1 }

theorem carryBound (u : Nat) (a : Account) (e : Nat) (positive : 0 < u) :
    (charge u a e).carry < u := Nat.mod_lt _ positive

theorem arithmeticFits (u : Nat) (a : Account) (e : Nat)
    (unitBound : u ≤ 16777216) (valid : a.carry < u)
    (sampleBound : e ≤ 2147483647) (quota : a.remaining ≤ 2147483647) :
    a.carry + e ≤ 4294967295 ∧ a.remaining * u ≤ cap := by
  have product := Nat.mul_le_mul quota unitBound
  unfold cap
  omega

theorem availablePositive (u : Nat) (a : Account) (valid : a.carry < u) :
    0 < available u a ↔ 0 < a.remaining := by
  unfold available
  constructor
  · intro h
    by_cases z : a.remaining = 0
    · simp [z] at h
    · omega
  · intro live
    have h := Nat.mul_le_mul_right u (show 1 ≤ a.remaining from live)
    rw [Nat.one_mul] at h
    omega

-- The implementation clamps long grants to MAX_INTERVAL. For samples it
-- accepts, this never changes the excess charged to either account.
theorem grantCap (a : Account) (u e : Nat) (small : e ≤ maxInterval) :
    e - min maxInterval (available u a) = e - available u a := by omega

theorem exactDebit (u : Nat) (a : Account) (e : Nat) :
    available u (charge u a e) = available u a - e := by
  simp only [available, charge, Nat.sub_mul, Nat.sub_sub]
  have eq := Nat.mod_add_div (a.carry + e) u
  rw [Nat.mul_comm u] at eq
  omega

theorem replenish (u budget period : Nat) (a : Account) (edge : a.left = 1) :
    available u (tick budget period a) = budget * u ∧
    (tick budget period a).counts = a.counts ∧
    (tick budget period a).peak = a.peak := by
  simp [tick, edge, available]

theorem noRefill (u budget period : Nat) (a : Account) (inside : a.left ≠ 1) :
    available u (tick budget period a) = available u a := by
  simp [tick, inside, available]

def bill (u : Nat) (a : Account) (xs : List Nat) := xs.foldl (charge u) a

theorem intervalDebit (u : Nat) (a : Account) (xs : List Nat) :
    available u (bill u a xs) = available u a - xs.sum := by
  induction xs generalizing a with
  | nil => simp [bill]
  | cons e xs ih =>
    change available u (bill u (charge u a e) xs) = _
    rw [ih, exactDebit, Nat.sub_sub, List.sum_cons]

theorem intervalCounts (u : Nat) (a : Account) (xs : List Nat) (valid : a.counts ≤ cap) :
    (bill u a xs).counts = min cap (a.counts + xs.sum) := by
  induction xs generalizing a with
  | nil => simp [bill, Nat.min_eq_right valid]
  | cons e xs ih =>
    change (bill u (charge u a e) xs).counts = _
    rw [ih _ (Nat.min_le_left _ _), List.sum_cons]
    simp only [charge]
    omega

-- An elapsed slice may run beyond its initial allowance by at most δ.
-- Dispatch must stop at exhaustion. δ is a hypothesis, not an observed WCET.
def guarded (u δ : Nat) (a : Account) : List Nat → Prop
  | [] => True
  | e :: xs => 0 < a.remaining ∧ e ≤ available u a + δ ∧ guarded u δ (charge u a e) xs

theorem intervalBound (u δ : Nat) (a : Account) (xs : List Nat)
    (positive : 0 < u) (ok : guarded u δ a xs) :
    xs.sum ≤ available u a + δ := by
  induction xs generalizing a with
  | nil => simp
  | cons e xs ih =>
    obtain ⟨_, timely, rest⟩ := ok
    rw [List.sum_cons]
    cases xs with
    | nil => simpa only [List.sum_nil, Nat.add_zero] using timely
    | cons f ys =>
      have bound := ih _ rest
      have live := (availablePositive u _ (carryBound u a e positive)).mpr rest.1
      rw [exactDebit] at bound live
      omega

theorem peakBound (u δ : Nat) (a : Account) (xs : List Nat)
    (ok : guarded u δ a xs) :
    (bill u a xs).peak ≤ max a.peak δ := by
  induction xs generalizing a with
  | nil => exact Nat.le_max_left _ _
  | cons e xs ih =>
    obtain ⟨_, timely, rest⟩ := ok
    apply Nat.le_trans (ih _ rest)
    simp only [charge]
    omega

-- A 32-bit counter sample is unambiguous only within one wrap.
def distance (start stop : Nat) := (stop + 4294967296 - start) % 4294967296

theorem counterWrap (start elapsed : Nat) (word : start < 4294967296)
    (short : elapsed < 4294967296) :
    distance start ((start + elapsed) % 4294967296) = elapsed := by
  unfold distance
  omega

-- Two threads with independent countdowns, sharing one app budget.
structure Group where
  first : Account
  second : Account
  owner : Account

structure Slice where
  thread : Bool
  elapsed : Nat

def Group.get (g : Group) (id : Bool) : Account := if id then g.second else g.first

def grant (u : Nat) (g : Group) (id : Bool) :=
  min maxInterval (min (available u (g.get id)) (available u g.owner))

def post (u : Nat) (g : Group) (x : Slice) : Group :=
  let owner := charge u g.owner x.elapsed
  if x.thread then { g with owner, second := charge u g.second x.elapsed }
  else { g with owner, first := charge u g.first x.elapsed }

def settle (u : Nat) (g : Group) (xs : List Slice) := xs.foldl (post u) g

def forApp (xs : List Slice) := xs.map Slice.elapsed

def forThread (id : Bool) : List Slice → List Nat
  | [] => []
  | x :: xs => if id = x.thread then x.elapsed :: forThread id xs else forThread id xs

theorem threadProjection (u : Nat) (g : Group) (xs : List Slice) (id : Bool) :
    (settle u g xs).get id = bill u (g.get id) (forThread id xs) := by
  induction xs generalizing g with
  | nil => rfl
  | cons x xs ih =>
    change (settle u (post u g x) xs).get id = _
    rw [ih, forThread]
    cases id <;> cases h : x.thread <;> simp [Group.get, post, bill, h]

theorem appProjection (u : Nat) (g : Group) (xs : List Slice) :
    (settle u g xs).owner = bill u g.owner (forApp xs) := by
  induction xs generalizing g with
  | nil => rfl
  | cons x xs ih =>
    change (settle u (post u g x) xs).owner = _
    rw [ih]
    cases h : x.thread <;> simp [post, forApp, bill, h]

theorem partitionSum (xs : List Slice) :
    (forApp xs).sum = (forThread false xs).sum + (forThread true xs).sum := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    cases h : x.thread <;> simp [forThread, forApp, h] at * <;> omega

theorem appConservation (u : Nat) (g : Group) (xs : List Slice) :
    available u (settle u g xs).owner = available u g.owner -
      ((forThread false xs).sum + (forThread true xs).sum) := by
  rw [appProjection, intervalDebit, partitionSum]

-- The comparator is set for the minimum of the thread and app grants.
-- The delay hypothesis applies once at each observation, including a switch.
def timely (u δ : Nat) (g : Group) : List Slice → Prop
  | [] => True
  | x :: xs => 0 < grant u g x.thread ∧ x.elapsed ≤ grant u g x.thread + δ ∧
               timely u δ (post u g x) xs

theorem appGuard (u δ : Nat) (g : Group) (xs : List Slice)
    (valid : g.owner.carry < u) (ok : timely u δ g xs) :
    guarded u δ g.owner (forApp xs) := by
  induction xs generalizing g with
  | nil => trivial
  | cons x xs ih =>
    obtain ⟨live, bound, rest⟩ := ok
    unfold grant at live bound
    have owner : (post u g x).owner = charge u g.owner x.elapsed := by
      cases h : x.thread <;> simp [post, h]
    have well : (post u g x).owner.carry < u := by
      rw [owner]
      exact carryBound _ _ _ (Nat.zero_lt_of_lt valid)
    have step := ih _ well rest
    rw [owner] at step
    exact ⟨(availablePositive u g.owner valid).mp (by omega), by omega, step⟩

theorem appIntervalBound (u δ : Nat) (g : Group) (xs : List Slice)
    (valid : g.owner.carry < u) (ok : timely u δ g xs) :
    (forThread false xs).sum + (forThread true xs).sum ≤ available u g.owner + δ := by
  rw [← partitionSum]
  exact intervalBound u δ _ _ (Nat.zero_lt_of_lt valid) (appGuard _ _ _ _ valid ok)

theorem threadGuard (u δ : Nat) (g : Group) (xs : List Slice) (id : Bool)
    (valid : (g.get id).carry < u) (ok : timely u δ g xs) :
    guarded u δ (g.get id) (forThread id xs) := by
  induction xs generalizing g with
  | nil => trivial
  | cons x xs ih =>
    obtain ⟨live, bound, rest⟩ := ok
    have child : (post u g x).get id =
        if id = x.thread then charge u (g.get id) x.elapsed else g.get id := by
      cases id <;> cases h : x.thread <;> simp [post, Group.get, h]
    by_cases hit : id = x.thread
    · rw [if_pos hit] at child
      have well : ((post u g x).get id).carry < u := by
        rw [child]
        exact carryBound _ _ _ (Nat.zero_lt_of_lt valid)
      have step := ih _ well rest
      rw [child] at step
      rw [forThread, if_pos hit]
      rw [← hit] at live bound
      unfold grant at live bound
      exact ⟨(availablePositive u _ valid).mp (by omega), by omega, step⟩
    · rw [if_neg hit] at child
      have step := ih _ (by rw [child]; exact valid) rest
      rw [child] at step
      rw [forThread, if_neg hit]
      exact step

theorem threadIntervalBound (u δ : Nat) (g : Group) (xs : List Slice) (id : Bool)
    (valid : (g.get id).carry < u) (ok : timely u δ g xs) :
    (forThread id xs).sum ≤ available u (g.get id) + δ := by
  exact intervalBound u δ _ _ (Nat.zero_lt_of_lt valid) (threadGuard _ _ _ _ id valid ok)

-- One projected account across arbitrary wall ticks. Other accounts can
-- replenish at different times. Omit other owners' slices and restarts,
-- which do not change this account. Count a refill only at its own edge.
inductive Ledger (u δ budget period : Nat) : Account → Account → Nat → Nat → Prop where
  | empty (a : Account) : Ledger u δ budget period a a 0 0
  | debit (a b : Account) (e spent refills : Nat)
      (live : 0 < available u a) (bound : e ≤ available u a + δ)
      (rest : Ledger u δ budget period (charge u a e) b spent refills) :
      Ledger u δ budget period a b (e + spent) refills
  | wall (a b : Account) (spent refills : Nat)
      (rest : Ledger u δ budget period (tick budget period a) b spent refills) :
      Ledger u δ budget period a b spent (if a.left = 1 then refills + 1 else refills)

-- While the account is live, it can exceed its grant once. Saturating
-- exhaustion removes that margin, including for subsequent zero slices.
def reserve (u δ : Nat) (a : Account) :=
  if available u a = 0 then 0 else available u a + δ

theorem debitReserve (u δ e : Nat) (a : Account)
    (live : 0 < available u a) (bound : e ≤ available u a + δ) :
    e + reserve u δ (charge u a e) ≤ reserve u δ a := by
  unfold reserve
  rw [exactDebit]
  split <;> split <;> omega

theorem replenishedSupply (u δ budget period : Nat) (a b : Account) (spent refills : Nat)
    (trace : Ledger u δ budget period a b spent refills) :
    spent + reserve u δ b ≤ reserve u δ a + refills * (budget * u + δ) := by
  induction trace with
  | empty a => simp
  | debit a b e spent refills live bound _ ih =>
    have paid := debitReserve _ _ _ _ live bound
    omega
  | wall a b spent refills _ ih =>
    by_cases edge : a.left = 1
    · rw [if_pos edge, Nat.succ_mul]
      have refill : reserve u δ (tick budget period a) ≤ budget * u + δ := by
        unfold reserve
        rw [(replenish u budget period a edge).1]
        split <;> omega
      omega
    · rw [if_neg edge]
      have keep : reserve u δ (tick budget period a) = reserve u δ a := by
        unfold reserve
        rw [noRefill u budget period a edge]
      rw [keep] at ih
      exact ih

-- Finite replay against kernel/tests/meter_model.rs. No release deadlines,
-- no windows and both threads active at observation points. A restart
-- resets only the scheduler's release state. A deferred debit always goes
-- to the outgoing thread, even when it has already been deactivated.
def initial : Group :=
  { first := { remaining := 2, left := 3 }
    second := { remaining := 4, left := 7 }
    owner := { remaining := 3, left := 5 } }

def advance (g : Group) : Group :=
  ⟨tick 2 3 g.first, tick 4 7 g.second, tick 3 5 g.owner⟩

def step (u : Nat) (g : Group) (op start stop : Nat) : Nat × Group :=
  if op = 4 then (0, initial)
  else if op = 3 then (0, g)
  else if op = 2 then (0, advance g)
  else
    let id := decide (op = 1 ∨ op = 7)
    let dt := distance start stop
    if dt > maxInterval then (5, g)
    else if op = 5 then (6, g)
    else if grant u g id = 0 then (4, g)
    else
      let next := post u g ⟨id, dt⟩
      let job := (decide ((next.get id).remaining = 0)).toNat
      let app := (decide (next.owner.remaining = 0)).toNat
      (job + 2 * app, next)

def snapshot (a : Account) : List Nat :=
  [a.remaining, a.used, a.exhaustions, a.counts, a.carry, a.peak, a.intervals]

def replay (file : String) : IO Unit := do
  let mut u := 1
  let mut g := initial
  for line in (← IO.FS.readFile file).splitOn "\n" do
    if line.isEmpty then continue
    let some [op, a, b] := (line.splitOn " ").mapM String.toNat?
      | throw (IO.userError "bad meter input")
    if op = 4 then u := b
    let (status, next) := step u g op a b
    g := next
    let left := grant u g false
    let right := grant u g true
    let mask := (decide (left > 0)).toNat + 2 * (decide (right > 0)).toNat
    let row := [op, a, b, status, mask, left, right] ++
      snapshot g.first ++ snapshot g.second ++ snapshot g.owner
    IO.println ("METER " ++ String.intercalate " " (row.map toString))

#print axioms carryBound
#print axioms arithmeticFits
#print axioms availablePositive
#print axioms grantCap
#print axioms exactDebit
#print axioms replenish
#print axioms noRefill
#print axioms intervalDebit
#print axioms intervalCounts
#print axioms intervalBound
#print axioms peakBound
#print axioms counterWrap
#print axioms threadProjection
#print axioms appProjection
#print axioms partitionSum
#print axioms appConservation
#print axioms appGuard
#print axioms appIntervalBound
#print axioms threadGuard
#print axioms threadIntervalBound
#print axioms debitReserve
#print axioms replenishedSupply

end SS.Meter

def main (args : List String) : IO Unit := do
  let [file] := args | throw (IO.userError "usage: lean --run SSMeter.lean input.txt")
  SS.Meter.replay file
