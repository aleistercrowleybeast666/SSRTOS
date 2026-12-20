import Std

/-!
Finite user-mode paths between job boundaries. A transition fetches one
ordinary instruction or the two-instruction MOV IP + SVC sequence. "Stop"
means reaching the next job-complete or fault-sleep SVC, not returning from
the kernel. No bound on interrupt interference or system-call duration is
derived from the code. All branch outcomes are kept.
-/
namespace SS

structure JobPc where
  atByte : Nat
  returns : List Nat
  deriving DecidableEq, Repr

structure JobCost where
  instructions : Nat
  services : Nat
  deriving DecidableEq, Repr

inductive JobOp where
  | stop
  | step (extraService : Nat) (next : JobPc)
  | branch (taken other : JobPc)
  deriving DecidableEq, Repr

abbrev JobDecode := JobPc → Option JobOp

def jobJoin (a b : JobCost) : JobCost :=
  ⟨max a.instructions b.instructions, max a.services b.services⟩

def jobCharge (c : JobCost) (service : Nat) : JobCost :=
  ⟨c.instructions + 1, c.services + service⟩

-- This executable checker fails on every unhandled instruction or overlong branch.
def jobBound (decode : JobDecode) : Nat → JobPc → Option JobCost
  | 0, _ => none
  | n + 1, q => do
    match ← decode q with
    | .stop => some ⟨1, 1⟩
    | .step svc t => return jobCharge (← jobBound decode n t) svc
    | .branch t f => return jobCharge (jobJoin (← jobBound decode n t) (← jobBound decode n f)) 0

-- Independent inductive specification. Every branch must have two finite
-- derivations, so acceptance cannot be obtained by discarding a longer edge.
inductive JobClosed (decode : JobDecode) : JobPc → JobCost → Prop where
  | stop {q} : decode q = some .stop → JobClosed decode q ⟨1,1⟩
  | step {q k t c} : decode q = some (.step k t) → JobClosed decode t c →
      JobClosed decode q (jobCharge c k)
  | branch {q t f a b} : decode q = some (.branch t f) → JobClosed decode t a →
      JobClosed decode f b → JobClosed decode q (jobCharge (jobJoin a b) 0)

theorem jobBoundSound {d : JobDecode} {fuel : Nat} {q : JobPc} {c : JobCost}
    (h : jobBound d fuel q = some c) : JobClosed d q c := by
  induction fuel generalizing q c with
  | zero => simp [jobBound] at h
  | succ n ih =>
    cases eq : d q with
    | none => simp [jobBound, eq] at h
    | some op =>
      cases op with
      | stop =>
        simp [jobBound, eq] at h
        subst c
        exact .stop eq
      | step k t =>
        cases a : jobBound d n t with
        | none => simp [jobBound, eq, a] at h
        | some r =>
          simp [jobBound, eq, a] at h
          subst c
          exact .step eq (ih a)
      | branch t f =>
        cases a : jobBound d n t with
        | none => simp [jobBound, eq, a] at h
        | some r =>
          cases b : jobBound d n f with
          | none => simp [jobBound, eq, a, b] at h
          | some v =>
            simp [jobBound, eq, a, b] at h
            subst c
            exact .branch eq (ih a) (ih b)

-- A finite execution may end at the boundary or at any prefix beforehand.
inductive JobPath (d : JobDecode) : JobPc → Nat → Nat → Bool → Prop where
  | pause {q} : JobPath d q 0 0 false
  | stop {q} : d q = some .stop → JobPath d q 1 1 true
  | step {q t k n m done} : d q = some (.step k t) → JobPath d t n m done →
      JobPath d q (n + 1) (m + k) done
  | branch {q t f u n m done} : d q = some (.branch t f) → (u = t ∨ u = f) →
      JobPath d u n m done → JobPath d q (n + 1) m done

theorem jobPathBound {d : JobDecode} {q : JobPc} {c : JobCost} {n m : Nat} {done : Bool}
    (safe : JobClosed d q c) (path : JobPath d q n m done) :
    n ≤ c.instructions ∧ m ≤ c.services := by
  induction path generalizing c with
  | pause => simp
  | stop dec =>
    cases safe with
    | stop => simp
    | step h _ | branch h _ _ => simp [dec] at h
  | step dec _ ih =>
    cases safe with
    | step h sub =>
      simp [dec] at h
      rcases h with ⟨rfl, rfl⟩
      have a := ih sub
      simp only [jobCharge]
      omega
    | stop h | branch h _ _ => simp [dec] at h
  | branch dec arm _ ih =>
    cases safe with
    | branch h left right =>
      simp [dec] at h
      rcases h with ⟨rfl, rfl⟩
      simp only [jobCharge, jobJoin]
      rcases arm with rfl | rfl
      · have a := ih left
        omega
      · have a := ih right
        omega
    | stop h | step h _ => simp [dec] at h

theorem jobPathExists {d : JobDecode} {q : JobPc} {c : JobCost}
    (safe : JobClosed d q c) : ∃ n m, JobPath d q n m true := by
  induction safe with
  | stop h => exact ⟨1, 1, .stop h⟩
  | step h _ ih =>
    obtain ⟨n,m,p⟩ := ih
    exact ⟨_, _, .step h p⟩
  | branch h _ _ ih _ =>
    obtain ⟨n,m,p⟩ := ih
    exact ⟨_, _, .branch h (.inl rfl) p⟩

theorem jobCycleBound {d : JobDecode} {q : JobPc} {c : JobCost} {n m : Nat} {done : Bool}
    (safe : JobClosed d q c) (path : JobPath d q n m done)
    (perInstruction perService cycles : Nat)
    (contract : cycles ≤ n * perInstruction + m * perService) :
    cycles ≤ c.instructions * perInstruction + c.services * perService := by
  obtain ⟨hn, hm⟩ := jobPathBound safe path
  exact Nat.le_trans contract (Nat.add_le_add
    (Nat.mul_le_mul_right _ hn) (Nat.mul_le_mul_right _ hm))

theorem jobWithinDeclared {d : JobDecode} {q : JobPc} {c : JobCost} {n m : Nat} {done : Bool}
    (safe : JobClosed d q c) (path : JobPath d q n m done)
    (perInstruction perService cycles period ticks : Nat)
    (contract : cycles ≤ n * perInstruction + m * perService)
    (margin : c.instructions * perInstruction + c.services * perService ≤ ticks * period) :
    cycles ≤ ticks * period :=
  Nat.le_trans (jobCycleBound safe path _ _ _ contract) margin

-- Strict subset of ARMv7-M Thumb used by examples/realtime. Byte offsets
-- are relative to the app's executable segment. The caller supplies an
-- immutable array of 16-bit halfwords, in little-endian address order.
-- It is a control-transfer model. The abstract call stack assumes the ABI
-- preserves saved return addresses, and that no instruction faults.
def jobFetch (text : Array Nat) (pc : Nat) : Option Nat := do
  guard (pc % 2 == 0)
  let h ← text[pc / 2]?
  guard (h < 65536)
  return h

def jobTarget (pc raw width : Nat) : Option Nat := do
  let offset := pc + 4 + raw * 2
  if raw * 2 < width then return offset
  guard (2 * width ≤ offset)
  return offset - 2 * width

-- The only admitted 16-bit nonbranches are immediate data operations on
-- low registers, stack-relative loads, literal loads, word stores and
-- these specific ALU/stack encodings. No computed writes to PC or IT.
def jobLinear16 (h : Nat) : Bool :=
  (0x2000 ≤ h && h < 0x2800) || (0x2800 ≤ h && h < 0x3000) ||
  (0x3000 ≤ h && h < 0x3800) || (0x4800 ≤ h && h < 0x5000) ||
  (0x6000 ≤ h && h < 0x6800) || (0x9800 ≤ h && h < 0xa000) ||
  [0x42a3, 0x4303, 0x4313, 0x45a1, 0x4604, 0x4606, 0x4668, 0xb008, 0xb088,
   0xb510, 0xb538].contains h

def jobLinear32 (h v : Nat) : Bool :=
  -- STMDB SP!, MVN.W, LDR.W, DMB ISH/SY, ADD.W, MLA.
  (h == 0xe92d && v == 0x43f8) || (h == 0xf06f && v == 0x0827) ||
  (h == 0xf8d7 && v == 0x9000) || (h == 0xf3bf && (v == 0x8f5b || v == 0x8f5f)) ||
  (h == 0xf100 && v == 0x0328) || (h == 0xfb08 && v == 0x3304)

def jobDecode (text : Array Nat) (s : JobPc) : Option JobOp := do
  let pc := s.atByte
  let h ← jobFetch text pc
  let atPc := fun target => JobPc.mk target s.returns
  if jobLinear16 h then return .step 0 (atPc (pc + 2))
  if h == 0x4770 || h == 0xbd10 then
    let next :: rest := s.returns | none
    return .step 0 ⟨next, rest⟩
  if 0xd000 ≤ h && h < 0xde00 then
    let target ← jobTarget pc (h % 256) 256
    return .branch (atPc target) (atPc (pc + 2))
  if h &&& 0xf500 == 0xb100 then
    let target := pc + 4 + ((h / 512 % 2) * 32 + (h / 8 % 32)) * 2
    return .branch (atPc target) (atPc (pc + 2))
  if 0xe000 ≤ h && h < 0xe800 then
    let target ← jobTarget pc (h % 2048) 2048
    return .step 0 (atPc target)
  let v ← jobFetch text (pc + 2)
  if jobLinear32 h v then return .step 0 (atPc (pc + 4))
  -- BL T1 restricted to backward calls within 4096 bytes. S=J1=J2=1,
  -- imm10=1023. The byte offset is -4096 + 2*imm11.
  if h == 0xf7ff && 0xf800 ≤ v then
    let sum := pc + 4 + 2 * (v % 2048)
    guard (4096 ≤ sum)
    return .step 0 ⟨sum - 4096, (pc + 4) :: s.returns⟩
  if h == 0xf04f && v / 256 == 12 then
    guard ((← jobFetch text (pc + 4)) == 0xdf01)
    match v % 256 with
    | 2 | 64 => return .stop
    | 1 | 65 => return .step 1 (atPc (pc + 6))
    | _ => none
  else none

-- Tightness is not required: a vector join may take componentwise maxima
-- from different paths. This upper bound also covers truncated prefixes.
theorem jobNoLongPrefix {d : JobDecode} {q : JobPc} {c : JobCost} {n m : Nat}
    (safe : JobClosed d q c) (more : c.instructions < n) :
    ¬ JobPath d q n m false := by
  intro path
  exact Nat.not_le.mpr more (jobPathBound safe path).1

theorem jobNoUnknownStart {d : JobDecode} {q : JobPc} {c : JobCost}
    (safe : JobClosed d q c) : d q ≠ none := by
  cases safe with
  | stop h | step h _ | branch h _ _ => simp [h]

theorem jobAtLeastOneService {d : JobDecode} {q : JobPc} {n m : Nat}
    (path : JobPath d q n m true) : 0 < m := by
  generalize h : true = done at path
  induction path with
  | pause => contradiction
  | stop => decide
  | step _ _ ih => exact Nat.lt_of_lt_of_le (ih h) (Nat.le_add_right _ _)
  | branch _ _ _ ih => exact ih h

#print axioms jobBoundSound
#print axioms jobPathBound
#print axioms jobPathExists
#print axioms jobCycleBound
#print axioms jobWithinDeclared
#print axioms jobNoLongPrefix
#print axioms jobNoUnknownStart
#print axioms jobAtLeastOneService

end SS
