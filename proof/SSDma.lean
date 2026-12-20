import Std

/-!
One DMA route (device 0), three notification slots, two applications.
Each step is serialized. The caller supplies sampled controller outcomes.
A ticket is a transfer identity, distinct from Life.generation. A stale
software token is not a model of a peripheral reporting a stale IRQ flag.
-/
namespace SS.Dma

def limit : Nat := 2147483647
def word : Nat := 4294967296
def threads : List Nat := [0, 1, 2]
def ownerOf (i : Nat) : Nat := if i < 2 then 0 else 1

structure Ticket where
  owner : Nat
  thread : Nat
  device : Nat
  generation : Nat
  deriving DecidableEq

structure Scope where
  owner : Nat
  thread : Option Nat

def matchesScope (t : Ticket) (q : Scope) : Bool :=
  t.owner == q.owner && (q.thread.isNone || q.thread == some t.thread)

structure Receipt where
  ticket : Ticket
  status : Nat

structure Flight where
  ticket : Ticket
  deadline : Nat
  -- 0 means that no staging lease was returned, even though Manager owns a slot.
  lease : Nat
  quarantined : Bool

structure Life where
  phase : Nat := 2
  generation : Nat := 1
  faults : Nat := 0
  consecutive : Nat := 0

structure State where
  issued : Nat := 0
  slot : Option Flight := none
  done : Nat → Option Receipt := fun _ => none
  note : Nat → Bool := fun _ => false
  waiting : Nat → Bool := fun _ => false
  down : Nat → Bool := fun _ => false
  life : Nat → Life := fun _ => {}

-- Absolute SsResult values. A successfully consumed receipt keeps its own
-- status in 'value'. 'calls' is a decimal event log, e.g. 345 = stop,
-- release, send notification. 'released' identifies the staging lease.
structure Reply where
  state : State
  code : Nat := 0
  value : Nat := 0
  calls : Nat := 0
  released : Nat := 0

structure Input where
  op : Nat
  owner : Nat
  thread : Nat
  device : Nat
  generation : Nat
  policy : Nat
  arg : Nat
  timeout : Nat
  now : Nat
  flags : Nat

def Input.token (i : Input) : Ticket := ⟨i.owner, i.thread, i.device, i.generation⟩
def Input.scope (i : Input) : Scope := ⟨i.owner, if i.thread = 255 then none else some i.thread⟩

def put {α : Type} (table : Nat → α) (index : Nat) (value : α) : Nat → α :=
  fun j => if j = index then value else table j

structure Grant where
  owner : Nat
  device : Nat
  rights : Nat
  first : Nat

def grants (owner policy : Nat) : List Grant :=
  match policy with
  | 0 => [⟨owner, 0, 0, 0⟩]
  | 1 => [⟨owner, 0, 2, 0⟩]   -- write
  | 2 => [⟨owner, 0, 32, 0⟩]  -- DMA
  | 3 => [⟨owner, 0, 34, 0⟩]
  | 4 => [⟨owner + 1, 0, 34, 0⟩]
  | 5 => [⟨owner, 1, 34, 0⟩]
  | 6 => [⟨owner, 0, 34, 1⟩]
  | 7 => [⟨owner, 0, 2, 0⟩, ⟨owner, 0, 32, 0⟩]
  | 8 => [⟨owner, 0, 35, 0⟩]
  | _ => []

-- UartDma uses endpoint 0. One capability must contain both bits.
def entitled (i : Input) : Bool :=
  (grants i.owner i.policy).any fun g =>
    g.owner == i.owner && g.device == i.device && (g.rights &&& 34) == 34 && g.first == 0

def active (s : State) : Option Flight :=
  s.slot.filter fun f => f.lease != 0

def busy (s : State) (q : Scope) : Bool :=
  s.slot.any fun f => matchesScope f.ticket q

def pending (s : State) (q : Scope) (idle : Bool) : Bool :=
  let occupied := match active s with
    | none => !idle
    | some f => matchesScope f.ticket q || f.quarantined
  occupied || threads.any fun j => (s.done j).any fun r => matchesScope r.ticket q

def shaped (i : Input) : Prop :=
  1 ≤ i.arg ∧ i.arg ≤ 64 ∧ i.thread < 3 ∧ 1 ≤ i.timeout ∧ i.timeout ≤ limit

instance (i : Input) : Decidable (shaped i) := by unfold shaped; infer_instance

def issuedFlight (s : State) (i : Input) (lease : Nat) : Flight :=
  ⟨⟨i.owner, i.thread, 0, s.issued + 1⟩, (i.now + i.timeout) % word, lease, false⟩

def stage (s : State) (i : Input) (lease : Nat) : Reply :=
  let f := issuedFlight s i lease
  let taken := { s with issued := s.issued + 1 }
  let stuck := { taken with slot := some { f with lease := 0, quarantined := true } }
  match i.flags with
  | 0 => { state := { taken with slot := some f }, calls := 12 }
  | 1 => { state := stuck, code := 6, calls := 1 }
  | 2 => { state := stuck, code := 6, calls := 12 }
  | 3 => { state := taken, code := 20, calls := 121 }
  | 5 => { state := taken, code := 11, calls := 121 }
  | _ => { state := stuck, code := 6, calls := 121 }

def submit (s : State) (i : Input) (lease : Nat) : Reply :=
  if ¬ shaped i then { state := s, code := 1 }
  else if !entitled i then { state := s, code := 5 }
  else if (active s).isSome || (s.done i.thread).isSome then { state := s, code := 6 }
  else if i.device ≠ 0 then { state := s, code := 1 }
  else if s.slot.isSome then { state := s, code := 6 }
  else if word - 1 ≤ s.issued then { state := s, code := 13 }
  else stage s i lease

def take (s : State) (i : Input) : Reply :=
  if !entitled i then { state := s, code := 5 }
  else if 3 ≤ i.thread then { state := s, code := 1 }
  else
    let owns := fun (t : Ticket) =>
      t.owner == i.owner && t.thread == i.thread && t.device == i.device
    match s.done i.thread with
    | some r =>
      if owns r.ticket then
        { state := { s with done := put s.done i.thread none }, value := r.status }
      else { state := s, code := 5 }
    | none =>
      if (active s).any (fun f => owns f.ticket) then { state := s, code := 6 }
      else { state := s, code := 3 }

def expired (s : State) (t : Ticket) (now : Nat) : Reply :=
  if t.device ≠ 0 then { state := s, code := 1 }
  else match s.slot with
    | none => { state := s, code := 7 }
    | some f =>
      if f.ticket ≠ t then { state := s, code := 7 }
      else if f.quarantined then { state := s, code := 11 }
      else { state := s, value := (decide ((now + word - f.deadline) % word ≤ limit)).toNat }

def quarantine (s : State) (f : Flight) : Reply :=
  { state := { s with slot := some { f with quarantined := true } }, code := 6, calls := 3 }

-- The state includes the notification sent only after successful completion.
-- All test threads have a notification slot and a live TCB on that path.
def complete (s : State) (t : Ticket) (status : Nat) (stop : Bool) : Reply :=
  match active s with
  | none => { state := s, code := 7 }
  | some f =>
    if f.ticket ≠ t ∨ f.quarantined then { state := s, code := 7 }
    else if !stop then quarantine s f
    else
      let next := { s with slot := none, done := put s.done t.thread (some ⟨t, status⟩),
                            note := put s.note t.thread true, waiting := put s.waiting t.thread false }
      { state := next, calls := 345, released := f.lease }

def purge (s : State) (q : Scope) : Nat → Option Receipt :=
  fun j => (s.done j).filter fun r => !matchesScope r.ticket q

def cancel (s : State) (q : Scope) (stop : Bool) : Reply :=
  let cleared := { s with done := purge s q }
  match (active s).filter (fun f => matchesScope f.ticket q) with
  | none => { state := cleared }
  | some f =>
    if stop then { state := { cleared with slot := none }, calls := 34, released := f.lease }
    else quarantine s f

-- A software projection of finish_control for a DMA-only device set.
-- 0/1/2/3/4/5 = Stopped/Starting/Running/Paused/Stopping/Faulted.
def phase (s : State) (owner p : Nat) : State :=
  { s with life := put s.life owner { s.life owner with phase := p } }

def removeThreads (s : State) (owner : Nat) : State :=
  { s with
    note := fun j => ownerOf j != owner && s.note j
    waiting := fun j => ownerOf j != owner && s.waiting j
    down := fun j => ownerOf j == owner || s.down j }

def sample (s : State) (owner : Nat) (idle : Bool) : Bool :=
  let q : Scope := ⟨owner, none⟩
  !(pending s q idle || busy s q)

def sampleEvent (s : State) (calls : Nat) : Nat :=
  if (active s).isNone then 10 * calls + 1 else calls

def initializeApp (s : State) (owner calls released : Nat) : Reply :=
  let g := (s.life owner).generation
  let up := { s with down := fun j => ownerOf j != owner && s.down j }
  if word - 1 ≤ g then
    { state := phase up owner 1, code := 13, calls := calls * 10 + 7, released }
  else
    { state := { up with life := put s.life owner { s.life owner with phase := 2, generation := g + 1 } },
      calls := calls * 10 + 7, released }

-- The idle value here is a fresh input, independent of cancel_transfers.
-- The remaining hazards represent a transaction, shared commit, or held lock.
def finish (s : State) (owner : Nat) (run idle other : Bool) (calls released : Nat) : Reply :=
  let log := sampleEvent s calls
  if !sample s owner idle || other then
    { state := phase s owner 5, code := 6, calls := log, released }
  else if run then initializeApp s owner log released
  else { state := phase s owner 0, calls := log, released }

def afterCancel (result : Reply) (owner : Nat) (restart firstIdle lastIdle other : Bool) : Reply :=
  let log := sampleEvent result.state result.calls
  if result.code != 0 || !sample result.state owner firstIdle then
    { result with code := 6, calls := log }
  else
    finish (removeThreads result.state owner) owner restart lastIdle other
      (log * 10 + 6) result.released

def stopApp (s : State) (owner : Nat) (restart stop firstIdle lastIdle other : Bool) : Reply :=
  afterCancel (cancel (phase s owner 4) ⟨owner, none⟩ stop) owner restart firstIdle lastIdle other

def control (s : State) (i : Input) : Reply :=
  let p := (s.life i.owner).phase
  let bad : Reply := { state := s, code := 8 }
  let external := i.flags.testBit 3 || i.flags.testBit 4 || i.flags.testBit 5
  let last := !i.flags.testBit 2
  match i.arg with
  | 0 => if p = 0 then finish s i.owner true last external 0 0 else bad
  | 2 => if p = 2 then { state := phase s i.owner 3 } else bad
  | 3 => if p = 3 then { state := phase s i.owner 2 } else bad
  | 1 | 4 =>
    if p = 2 ∨ p = 3 ∨ p = 5 then
      stopApp s i.owner (i.arg == 4) (!i.flags.testBit 0) (!i.flags.testBit 1) last external
    else bad
  | _ => bad

-- Automatic quarantine uses the current limit of two restarts. There is
-- no health acknowledgement in these traces. See SSAssurance.retryExact.
def fault (s : State) (i : Input) : Reply :=
  let old := s.life i.owner
  let failed := { old with phase := 5, faults := min (old.faults + 1) (word - 1),
                           consecutive := min (old.consecutive + 1) 255 }
  let restart := old.consecutive < 2 ∧ i.arg ≠ 0
  control { s with life := put s.life i.owner failed } { i with arg := if restart then 4 else 1 }

def step (s : State) (i : Input) (lease : Nat) : Reply :=
  match i.op with
  | 0 => { state := {} }
  | 1 => submit s i lease
  | 2 => complete s i.token i.arg (!i.flags.testBit 0)
  | 3 => cancel s i.scope (!i.flags.testBit 0)
  | 4 => take s i
  | 5 => expired s i.token i.now
  | 6 => { state := s, value := (pending s i.scope (!i.flags.testBit 0)).toNat,
           calls := sampleEvent s 0 }
  | 7 => control s i
  | 8 =>
    if s.note i.thread then
      { state := { s with note := put s.note i.thread false }, value := 2147483648 }
    else { state := s, code := 3 }
  | 9 =>
    if s.note i.thread then { state := s }
    else if s.waiting i.thread || s.down i.thread then { state := s, code := 8 }
    else { state := { s with waiting := put s.waiting i.thread true } }
  | 10 => fault s i
  | _ => { state := s, code := 12 }

def scopes : List Scope := [⟨0, none⟩, ⟨1, none⟩, ⟨0, some 0⟩, ⟨0, some 1⟩, ⟨1, some 2⟩]

def mask {α : Type} (xs : List α) (f : α → Bool) : Nat :=
  xs.foldr (fun x acc => (f x).toNat + 2 * acc) 0

def snapshot (r : Reply) : List Nat :=
  let s := r.state
  let t := ((active s).map Flight.ticket).getD ⟨0, 0, 0, 0⟩
  [r.code, r.value, r.calls, r.released, t.owner, t.thread, t.device, t.generation,
   mask scopes (busy s), mask scopes (fun q => pending s q true),
   mask scopes (fun q => pending s q false), mask threads s.note, mask threads s.waiting,
   mask threads s.down, (s.life 0).phase, (s.life 0).generation,
   (s.life 1).phase, (s.life 1).generation, (s.life 0).faults, (s.life 1).faults]

def replay (file : String) : IO Unit := do
  let mut s : State := {}
  let mut sequence := 0
  for line in (← IO.FS.lines file) do
    let some [op, owner, thread, dev, gen, policy, arg, timeout, now, flags] :=
        (line.splitOn " ").mapM String.toNat? | throw (IO.userError "bad DMA input")
    sequence := sequence + 1
    let i : Input := ⟨op, owner, thread, dev, gen, policy, arg, timeout, now, flags⟩
    let r := step s i sequence
    s := r.state
    IO.println ("DMA " ++ String.intercalate " " ((sequence :: snapshot r).map toString))

-- Each equality of whole replies includes all state, release and callback effects.
theorem badTimeoutUniform (s : State) (i : Input) (lease : Nat)
    (bad : i.timeout = 0 ∨ limit < i.timeout) :
    submit s i lease = { state := s, code := 1 } := by
  have no : ¬ shaped i := by unfold shaped; omega
  simp [submit, no]

theorem deniedSubmit (s : State) (i : Input) (lease : Nat)
    (valid : shaped i) (no : entitled i = false) :
    submit s i lease = { state := s, code := 5 } := by
  simp [submit, valid, no]

theorem deniedTake (s : State) (i : Input) (no : entitled i = false) :
    take s i = { state := s, code := 5 } := by
  simp [take, no]

theorem consumeOnce (s : State) (i : Input) (r : Receipt)
    (yes : entitled i = true) (valid : i.thread < 3) (found : s.done i.thread = some r)
    (own : r.ticket.owner = i.owner) (slot : r.ticket.thread = i.thread)
    (device : r.ticket.device = i.device) :
    take s i = { state := { s with done := put s.done i.thread none }, value := r.status } ∧
    (take s i).state.done i.thread = none := by
  simp [take, yes, Nat.not_le.mpr valid, found, own, slot, device, put]

theorem cannotWrap (s : State) (i : Input) (lease : Nat)
    (valid : shaped i) (yes : entitled i = true) (dev : i.device = 0)
    (idle : s.slot = none) (free : s.done i.thread = none) (maxed : s.issued = word - 1) :
    submit s i lease = { state := s, code := 13 } := by
  simp [submit, valid, yes, dev, active, idle, free, maxed]

theorem staleComplete (s : State) (t : Ticket) (status : Nat) (stop : Bool)
    (stale : (active s).map Flight.ticket ≠ some t) :
    complete s t status stop = { state := s, code := 7 } := by
  cases a : active s with
  | none => simp [complete, a]
  | some f =>
    have ne : f.ticket ≠ t := by simpa [a] using stale
    simp [complete, a, ne]

theorem noLateCompletionOnReuse (s : State) (i : Input) (lease : Nat)
    (valid : shaped i) (yes : entitled i = true) (dev : i.device = 0)
    (idle : s.slot = none) (free : s.done i.thread = none)
    (room : s.issued < word - 1) (started : i.flags = 0) (held : lease ≠ 0)
    (old : Ticket) (prior : old.generation ≤ s.issued) (status : Nat) (stop : Bool) :
    let next := (submit s i lease).state
    next.issued = s.issued + 1 ∧ next.issued ≤ word - 1 ∧
      complete next old status stop = { state := next, code := 7 } := by
  have ok : submit s i lease =
      { state := { s with issued := s.issued + 1, slot := some (issuedFlight s i lease) },
        calls := 12 } := by
    simp [submit, valid, yes, dev, active, idle, free, Nat.not_le.mpr room, stage, started]
  rw [ok]
  refine ⟨rfl, Nat.succ_le_of_lt room, staleComplete _ _ _ _ ?_⟩
  have newer : (issuedFlight s i lease).ticket ≠ old := by
    intro eq
    have h := congrArg Ticket.generation eq
    simp only [issuedFlight] at h
    omega
  have alive : (issuedFlight s i lease).lease ≠ 0 := held
  simp [active, alive, newer]

theorem failedStop (s : State) (f : Flight) (status : Nat) (now : active s = some f)
    (live : f.quarantined = false) :
    complete s f.ticket status false = quarantine s f := by
  simp [complete, now, live]

theorem quarantineRetainsLease (s : State) (f : Flight) (held : f.lease ≠ 0)
    (status : Nat) (stop : Bool) :
    let q := (quarantine s f).state
    active q = some { f with quarantined := true } ∧
      complete q f.ticket status stop = { state := q, code := 7 } := by
  simp [quarantine, active, held, complete, Option.filter]

theorem onlyMatchingCancel (s : State) (f : Flight) (q : Scope)
    (now : active s = some f) (unrelated : matchesScope f.ticket q = false) (stop : Bool) :
    cancel s q stop = { state := { s with done := purge s q } } := by
  simp [cancel, now, unrelated, Option.filter]

theorem retryOwnerCancel (s : State) (f : Flight) (q : Scope)
    (held : f.lease ≠ 0) (own : matchesScope f.ticket q = true) :
    let stuck := (quarantine s f).state
    let result := cancel stuck q true
    result.code = 0 ∧ result.released = f.lease ∧ result.calls = 34 ∧ result.state.slot = none ∧
    result.state.note = s.note ∧ result.state.waiting = s.waiting := by
  simp [quarantine, cancel, active, held, own, Option.filter]

theorem noLeaseStillBlocked (s : State) (f : Flight) (owner : Nat)
    (stuck : s.slot = some f) (lost : f.lease = 0) (own : f.ticket.owner = owner) :
    sample (cancel s ⟨owner, none⟩ true).state owner true = false := by
  simp [sample, cancel, active, busy, matchesScope, stuck, lost, own, Option.filter, Option.any]

theorem cancelNeverPosts (s : State) (q : Scope) (stop : Bool) :
    (cancel s q stop).state.note = s.note ∧
    (cancel s q stop).state.waiting = s.waiting := by
  cases sel : (active s).filter (fun f => matchesScope f.ticket q) <;>
    cases stop <;> simp [cancel, sel, quarantine]

theorem cancelPreservesPeer (s : State) (q : Scope) (stop : Bool) (j : Nat) (r : Receipt)
    (present : s.done j = some r) (peer : matchesScope r.ticket q = false) :
    (cancel s q stop).state.done j = some r := by
  cases sel : (active s).filter (fun f => matchesScope f.ticket q) <;>
    cases stop <;> simp only [cancel, sel] <;> simp [quarantine, purge, present, Option.filter, peer]

theorem cancelRemovesOwnReceipt (s : State) (q : Scope) (stop : Bool) (j : Nat) (r : Receipt)
    (present : s.done j = some r) (own : matchesScope r.ticket q = true)
    (ok : (cancel s q stop).code = 0) :
    (cancel s q stop).state.done j = none := by
  cases sel : (active s).filter (fun f => matchesScope f.ticket q) <;>
    cases stop <;> simp only [cancel, sel] at ok ⊢ <;> simp [quarantine, purge, present, Option.filter, own] at ok ⊢

theorem successfulCompletion (s : State) (f : Flight) (status : Nat)
    (now : active s = some f) (live : f.quarantined = false) :
    let r := complete s f.ticket status true
    r.state.slot = none ∧ r.released = f.lease ∧
    r.state.done f.ticket.thread = some ⟨f.ticket, status⟩ ∧
    r.state.note f.ticket.thread = true ∧ r.state.waiting f.ticket.thread = false := by
  simp [complete, now, live, put]

theorem secondSampleBlocks (r : Reply) (owner : Nat) (restart : Bool)
    (ok : r.code = 0) (early : sample r.state owner true = true)
    (empty : r.state.slot = none) :
    let result := afterCancel r owner restart true false false
    result.code = 6 ∧ (result.state.life owner).phase = 5 ∧
    (result.state.life owner).generation = (r.state.life owner).generation := by
  have late : sample (removeThreads r.state owner) owner false = false := by
    simp [sample, pending, active, removeThreads, empty]
  simp [afterCancel, ok, early, finish, late, phase, put]
  rfl

theorem restartStartsClean (s : State) (owner : Nat) (lastIdle other : Bool) (log release : Nat)
    (ok : (finish (removeThreads s owner) owner true lastIdle other log release).code = 0) :
    let next := (finish (removeThreads s owner) owner true lastIdle other log release).state
    sample (removeThreads s owner) owner lastIdle = true ∧ other = false ∧
    next.life owner = { s.life owner with phase := 2, generation := (s.life owner).generation + 1 } ∧
    (∀ j, ownerOf j = owner → next.note j = false ∧ next.waiting j = false ∧ next.down j = false) := by
  have safe : sample (removeThreads s owner) owner lastIdle = true ∧ other = false := by
    cases h : sample (removeThreads s owner) owner lastIdle <;>
      cases other <;> simp [finish, h] at ok ⊢
  have room : ¬word - 1 ≤ ((removeThreads s owner).life owner).generation := by
    intro full
    simp [finish, safe.1, safe.2, initializeApp, full] at ok
  simp [finish, safe.1, safe.2, initializeApp, room, put]
  refine ⟨⟨rfl, rfl, rfl⟩, ?_⟩
  intro j hj
  simp [removeThreads, hj]

theorem unresolvedTicketForbidsReuse (s : State) (f : Flight) (owner : Nat)
    (run idle other : Bool) (log release : Nat) (openSlot : s.slot = some f)
    (own : f.ticket.owner = owner) :
    (finish s owner run idle other log release).code = 6 := by
  have unsafeSlot : sample s owner idle = false := by
    simp [sample, busy, openSlot, Option.any, matchesScope, own]
  simp [finish, unsafeSlot]

theorem oneGrantMustSuffice (i : Input) (yes : entitled i = true) :
    ∃ g ∈ grants i.owner i.policy, g.owner = i.owner ∧ g.device = i.device ∧
      g.rights &&& 34 = 34 ∧ g.first = 0 := by
  simpa [entitled, List.any_eq_true, and_assoc] using yes

theorem failedCancelNoReuse (s : State) (owner : Nat) (f : Flight)
    (restart firstIdle lastIdle other : Bool) (now : active s = some f)
    (own : f.ticket.owner = owner) :
    let result := stopApp s owner restart false firstIdle lastIdle other
    result.code = 6 ∧ result.calls = 3 ∧ result.released = 0 ∧
    (result.state.life owner).generation = (s.life owner).generation ∧
    (result.state.life owner).phase = 4 := by
  have same : active (phase s owner 4) = some f := now
  have hold : f.lease ≠ 0 := by
    unfold active at now
    cases h : s.slot with
    | none => simp [h] at now
    | some t =>
      by_cases z : t.lease = 0
      · simp [h, Option.filter, z] at now
      · have eq : t = f := by simpa [h, Option.filter, z] using now
        exact eq ▸ z
  have failed : cancel (phase s owner 4) ⟨owner, none⟩ false = quarantine (phase s owner 4) f := by
    simp [cancel, same, matchesScope, Option.filter, own]
  simp only [stopApp, failed]
  simp [afterCancel, quarantine, sampleEvent, active, Option.filter, hold, phase, put]

theorem unrelatedActiveMayContinue (s : State) (owner : Nat) (f : Flight) (idle : Bool)
    (flight : s.slot = some f) (held : f.lease ≠ 0) (live : f.quarantined = false)
    (other : f.ticket.owner ≠ owner)
    (clear : threads.any (fun j => (s.done j).any
      (fun r => matchesScope r.ticket ⟨owner, none⟩)) = false) :
    sample s owner idle = true := by
  have activeNow : active s = some f := by simp [active, flight, Option.filter, held]
  have quiet : busy s ⟨owner, none⟩ = false := by
    simp [busy, flight, Option.any, matchesScope, other]
  have safe : pending s ⟨owner, none⟩ idle = false := by
    simp only [pending, activeNow, clear]
    simp [matchesScope, other, live]
  simp [sample, safe, quiet]

-- After successful cleanup, the old owner has no active ticket at all.
-- Once the next submission succeeds, noLateCompletionOnReuse applies.
theorem releasedOwnerCannotWake (s : State) (owner : Nat)
    (run idle other : Bool) (log release : Nat) (old : Ticket) (status : Nat) (stop : Bool)
    (own : old.owner = owner)
    (ok : (finish s owner run idle other log release).code = 0) :
    let next := (finish s owner run idle other log release).state
    complete next old status stop = { state := next, code := 7 } := by
  have quiet : busy s ⟨owner, none⟩ = false := by
    cases b : busy s ⟨owner, none⟩
    · rfl
    · simp [finish, sample, b] at ok
  have same : (finish s owner run idle other log release).state.slot = s.slot := by
    unfold finish
    split
    · rfl
    · split
      · simp only [initializeApp]
        split <;> rfl
      · rfl
  apply staleComplete
  intro accepted
  unfold active at accepted
  rw [same] at accepted
  cases row : s.slot with
  | none => simp [row] at accepted
  | some f =>
    by_cases lost : f.lease = 0
    · simp [row, Option.filter, lost] at accepted
    · have eq : f.ticket = old := by simpa [row, Option.filter, lost] using accepted
      simp [busy, row, Option.any, eq, matchesScope, own] at quiet

#print axioms releasedOwnerCannotWake
#print axioms unrelatedActiveMayContinue
#print axioms badTimeoutUniform
#print axioms deniedSubmit
#print axioms deniedTake
#print axioms consumeOnce
#print axioms cannotWrap
#print axioms staleComplete
#print axioms noLateCompletionOnReuse
#print axioms failedStop
#print axioms quarantineRetainsLease
#print axioms onlyMatchingCancel
#print axioms retryOwnerCancel
#print axioms noLeaseStillBlocked
#print axioms cancelNeverPosts
#print axioms cancelPreservesPeer
#print axioms cancelRemovesOwnReceipt
#print axioms successfulCompletion
#print axioms secondSampleBlocks
#print axioms restartStartsClean
#print axioms unresolvedTicketForbidsReuse
#print axioms oneGrantMustSuffice
#print axioms failedCancelNoReuse

end SS.Dma

def main (args : List String) : IO Unit := do
  let [file] := args | throw (IO.userError "usage: lean --run SSDma.lean input.txt")
  SS.Dma.replay file
