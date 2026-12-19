import Std

/-! SSRTOS block ownership, FIFO ordering and memory bounds. Each successful
    operation below is one indivisible kernel transaction. The model does not
    give isolation between native modules in the same application. -/
namespace SS

inductive LeasePhase where
  | free
  | held (owner : Nat)
  | queued (target : Nat)
  deriving DecidableEq

structure Lease where
  gen : Nat
  phase : LeasePhase
  deriving DecidableEq

def leasePermits (s : Lease) (who generation : Nat) : Prop :=
  s.gen = generation ∧ s.phase = .held who

def leaseMark (s : Lease) : Nat := 3 * s.gen +
  match s.phase with
  | .queued _ => 0
  | .held _ => 1
  | .free => 2

inductive LeaseStep : Lease → Lease → Prop where
  | acquire (g a : Nat) (room : g < 18446744073709551615) :
      LeaseStep ⟨g, .free⟩ ⟨g+1, .held a⟩
  | send (g a b : Nat) (room : g < 18446744073709551615) :
      LeaseStep ⟨g, .held a⟩ ⟨g+1, .queued b⟩
  | receive (g b : Nat) :
      LeaseStep ⟨g, .queued b⟩ ⟨g, .held b⟩
  | release (g a : Nat) :
      LeaseStep ⟨g, .held a⟩ ⟨g, .free⟩
  | cancel (g b : Nat) :
      LeaseStep ⟨g, .queued b⟩ ⟨g, .free⟩

inductive LeaseTrace : Lease → Lease → Prop where
  | empty (s : Lease) : LeaseTrace s s
  | next {a b c : Lease} (past : LeaseTrace a b) (act : LeaseStep b c) : LeaseTrace a c

theorem leaseOneOwner (s : Lease) (a b ga gb : Nat)
    (left : leasePermits s a ga) (right : leasePermits s b gb) :
    a = b ∧ ga = gb := by
  have same := left.2.symm.trans right.2
  exact ⟨LeasePhase.held.inj same, left.1.symm.trans right.1⟩

theorem leaseStrictIncrease (s t : Lease) (stepOk : LeaseStep s t) :
    leaseMark s < leaseMark t := by
  cases stepOk <;> simp [leaseMark] <;> omega

theorem leaseTraceBounds (s t : Lease) (trace : LeaseTrace s t)
    (start : s.gen ≤ 18446744073709551615) :
    leaseMark s ≤ leaseMark t ∧ s.gen ≤ t.gen ∧ t.gen ≤ 18446744073709551615 := by
  induction trace with
  | empty => exact ⟨Nat.le_refl _, Nat.le_refl _, start⟩
  | @next b c _ act ih =>
    obtain ⟨h, lo, hi⟩ := ih
    refine ⟨Nat.le_trans h (Nat.le_of_lt (leaseStrictIncrease b c act)), ?_⟩
    cases act <;> simp only at * <;> omega

theorem leaseOldTokenNeverReturns (s t u : Lease) (a b g : Nat)
    (initial : s.gen ≤ 18446744073709551615) (held : leasePermits s a g)
    (changed : LeaseStep s t) (later : LeaseTrace t u) :
    ¬ leasePermits u b g := by
  intro again
  have bounded := leaseTraceBounds s t (.next (.empty s) changed) initial
  have rest := leaseTraceBounds t u later bounded.2.2
  have increase := Nat.lt_of_lt_of_le (leaseStrictIncrease s t changed) rest.1
  simp [leaseMark, held.1, held.2, again.1, again.2] at increase

theorem leaseRetired (t : Lease) : ¬ LeaseStep ⟨18446744073709551615, .free⟩ t := by
  intro h
  cases h
  omega

theorem leaseUnclaimed (target who g k : Nat) :
    ¬ leasePermits ⟨g, .queued target⟩ who k := by
  simp [leasePermits]

theorem leaseReceiver (target g : Nat) (t : Lease)
    (ok : LeaseStep ⟨g, .queued target⟩ t) :
    leasePermits t target g ∨ t = ⟨g, .free⟩ := by
  cases ok <;> simp [leasePermits]

theorem leaseSlotBound (base i count stride limit : Nat)
    (inside : i < count) (reserved : base + count * stride ≤ limit) :
    base + i * stride + stride ≤ limit := by
  have h := Nat.mul_le_mul_right stride (Nat.succ_le_of_lt inside)
  rw [Nat.succ_mul] at h
  omega

theorem leaseSlotSeparation (base i j stride : Nat) (earlier : i < j) :
    base + i * stride + stride ≤ base + j * stride :=
  leaseSlotBound base i j stride _ earlier (Nat.le_refl _)

theorem leaseFifoDequeue (q : List Nat) (accept : Nat → Bool) (slot : Nat)
    (pick : q.find? accept = some slot) :
    accept slot ∧ ∃ left right, q = left ++ slot :: right ∧
      (∀ x ∈ left, !accept x) ∧ q.eraseP accept = left ++ right := by
  obtain ⟨ok, left, right, eq, skipped⟩ := List.find?_eq_some_iff_append.mp pick
  refine ⟨ok, left, right, eq, skipped, ?_⟩
  rw [eq, List.eraseP_append_right, List.eraseP_cons_of_pos ok]
  simpa using skipped

theorem leaseNoSecondDelivery (q : List Nat) (accept : Nat → Bool) (slot : Nat)
    (unique : q.Nodup) (pick : q.find? accept = some slot) :
    slot ∉ q.eraseP accept ∧ (q.eraseP accept).Nodup := by
  obtain ⟨_, left, right, eq, _, rest⟩ := leaseFifoDequeue q accept slot pick
  refine ⟨?_, List.Nodup.eraseP _ unique⟩
  rw [rest, List.mem_append]
  rw [eq] at unique
  have pairs := List.pairwise_append.mp unique
  have tail := (List.nodup_cons.mp pairs.2.1).1
  rintro (h|h)
  · exact (pairs.2.2 slot h slot (by simp)) rfl
  · exact tail h

theorem leaseFifoAppend (q : List Nat) (i : Nat)
    (uniq : q.Nodup) (absent : i ∉ q) :
    (q ++ [i]).Nodup := by
  refine List.pairwise_append.mpr ⟨uniq, by simp, ?_⟩
  intro a ha b hb
  have hi := List.mem_singleton.mp hb
  subst b
  exact fun e => absent (e ▸ ha)

theorem leaseFifoCancel (q : List Nat) (keep : Nat → Bool) (uniq : q.Nodup) :
    (q.filter keep).Nodup ∧ (q.filter keep).Sublist q := by
  exact ⟨List.Nodup.sublist List.filter_sublist uniq, List.filter_sublist⟩

theorem leaseCountSubset (q allowed : List Nat) (uniq : q.Nodup) (within : q ⊆ allowed) :
    q.length ≤ allowed.length := by
  induction q generalizing allowed with
  | nil => simp
  | cons a xs ih =>
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp uniq
    have found : a ∈ allowed := within (by simp)
    have pos := List.length_pos_of_mem found
    have small : xs ⊆ allowed.erase a := by
      intro x hx
      have diff : x ≠ a := fun eq => fresh (eq ▸ hx)
      exact (List.mem_erase_of_ne diff).mpr (within (by simp [hx]))
    have size := ih (allowed.erase a) rest small
    rw [List.length_erase_of_mem found] at size
    simp only [List.length_cons]
    omega

theorem leaseFifoCapacity (q : List Nat) (i capacity : Nat) (uniq : q.Nodup)
    (valid : ∀ x ∈ q, x < capacity) (inside : i < capacity) (free : i ∉ q) :
    q.length < capacity := by
  have within : q ++ [i] ⊆ List.range capacity := by
    intro a h
    rw [List.mem_range]
    rcases List.mem_append.mp h with h | h
    · exact valid a h
    · simpa [List.mem_singleton.mp h] using inside
  have size := leaseCountSubset (q ++ [i]) _ (leaseFifoAppend q i uniq free) within
  simpa using size

/-- Queued indices and slot states encode precisely the same deliveries. -/
def leaseCoherent (q : List Nat) (capacity : Nat) (p : Nat → LeasePhase) : Prop :=
  q.Nodup ∧ ∀ i, i ∈ q ↔ i < capacity ∧ ∃ w, p i = .queued w

def leaseChange (p : Nat → LeasePhase) (i : Nat) (next : LeasePhase) : Nat → LeasePhase :=
  fun j => if j = i then next else p j

theorem leaseInitiallyCoherent (n : Nat) : leaseCoherent [] n (fun _ => .free) := by
  simp [leaseCoherent]

theorem leaseTransferSafe (q : List Nat) (n i a b : Nat) (p : Nat → LeasePhase)
    (ok : leaseCoherent q n p) (inside : i < n) (held : p i = .held a) :
    q.length < n ∧ leaseCoherent (q ++ [i]) n (leaseChange p i (.queued b)) := by
  have fresh : i ∉ q := by
    rw [ok.2]
    simp [held]
  have bound : ∀ j ∈ q, j < n := fun j mem => ((ok.2 j).mp mem).1
  refine ⟨leaseFifoCapacity q i n ok.1 bound inside fresh, leaseFifoAppend q i ok.1 fresh, ?_⟩
  intro j
  by_cases eq : j = i
  · subst j
    simp [leaseChange, inside]
  · simp [leaseChange, eq, ok.2]

theorem leaseNonQueuedChange (q : List Nat) (n i : Nat) (p : Nat → LeasePhase)
    (v : LeasePhase) (ok : leaseCoherent q n p) (absent : i ∉ q)
    (nonq : ∀ t, v ≠ .queued t) :
    leaseCoherent q n (leaseChange p i v) := by
  refine ⟨ok.1, ?_⟩
  intro j
  by_cases eq : j = i
  · subst j
    simp [absent, leaseChange, nonq]
  · simp [eq, leaseChange, ok.2]

theorem leasePopKeepsOthers (q : List Nat) (test : Nat → Bool) (i j : Nat)
    (pick : q.find? test = some i) (diff : j ≠ i) :
    j ∈ q.eraseP test ↔ j ∈ q := by
  obtain ⟨_, before, after, eq, _, rest⟩ := leaseFifoDequeue q test i pick
  rw [rest, eq]
  simp [diff]

theorem leaseReceiveSafe (q : List Nat) (n i recipient : Nat) (p : Nat → LeasePhase)
    (test : Nat → Bool) (ok : leaseCoherent q n p)
    (target : ∀ j, test j → p j = .queued recipient)
    (pick : q.find? test = some i) :
    p i = .queued recipient ∧ i < n ∧
      leaseCoherent (q.eraseP test) n (leaseChange p i (.held recipient)) := by
  have missing := leaseNoSecondDelivery q test i ok.1 pick
  have hit := List.mem_of_find?_eq_some pick
  refine ⟨target i (leaseFifoDequeue q test i pick).1, ((ok.2 i).mp hit).1, missing.2, ?_⟩
  intro j
  by_cases eq : j = i
  · subst j
    simp [missing.1, leaseChange]
  · rw [leasePopKeepsOthers q test i j pick eq]
    simpa [leaseChange, eq] using ok.2 j

theorem leaseRevokeSafe (q : List Nat) (n : Nat) (p : Nat → LeasePhase)
    (keep : Nat → Bool) (ok : leaseCoherent q n p) :
    leaseCoherent (q.filter keep) n (fun j => if keep j then p j else .free) := by
  refine ⟨(leaseFifoCancel q keep ok.1).1, ?_⟩
  intro j
  cases h : keep j <;> simp [h, ok.2]

/-- The C wire representation uses two aligned words on 32-bit targets. -/
theorem leaseWordEncoding (g : Nat) (ok : g ≤ 18446744073709551615) :
    g % 4294967296 ≤ 4294967295 ∧ g / 4294967296 ≤ 4294967295 ∧
    g % 4294967296 + (g / 4294967296) * 4294967296 = g := by
  omega

theorem leaseWordCarry (hi : Nat) (room : hi < 4294967295) :
    let g := hi * 4294967296 + 4294967295
    (g+1) % 4294967296 = 0 ∧ (g+1) / 4294967296 = hi+1 ∧
    g + 1 ≤ 18446744073709551615 := by
  simp only
  omega

#print axioms leaseOneOwner
#print axioms leaseStrictIncrease
#print axioms leaseTraceBounds
#print axioms leaseOldTokenNeverReturns
#print axioms leaseRetired
#print axioms leaseUnclaimed
#print axioms leaseReceiver
#print axioms leaseSlotBound
#print axioms leaseSlotSeparation
#print axioms leaseFifoDequeue
#print axioms leaseNoSecondDelivery
#print axioms leaseFifoAppend
#print axioms leaseFifoCancel
#print axioms leaseCountSubset
#print axioms leaseFifoCapacity
#print axioms leaseInitiallyCoherent
#print axioms leaseTransferSafe
#print axioms leaseNonQueuedChange
#print axioms leasePopKeepsOthers
#print axioms leaseReceiveSafe
#print axioms leaseRevokeSafe
#print axioms leaseWordEncoding
#print axioms leaseWordCarry

end SS
