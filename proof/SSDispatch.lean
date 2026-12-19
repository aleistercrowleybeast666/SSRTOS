import SSPartition
namespace SS

/-!
Projection of the complete firmware's SSP1 observations onto the eight-tick
probe. The integer event byte is injective only for this three-worker
fixture. Full kernel traces keep 32-bit deadline and release masks.
-/

structure DispatchView where
  worker : Nat
  flags : Nat
  due : Nat
  release : Nat
  deriving DecidableEq

def DispatchView.valid (v : DispatchView) : Prop :=
  v.worker < 4 ∧ v.flags < 4 ∧ v.due < 8 ∧ v.release < 2

def DispatchView.encode (v : DispatchView) : Nat :=
  v.worker + 4*v.flags + 16*v.due + 128*v.release

def dispatchDecode (n : Nat) : DispatchView :=
  ⟨n % 4, n / 4 % 4, n / 16 % 8, n / 128⟩

theorem dispatchOctet (v : DispatchView) (h : v.valid) : v.encode < 256 := by
  unfold DispatchView.valid at h
  unfold DispatchView.encode
  omega

theorem dispatchDecodeEncode (v : DispatchView) (h : v.valid) :
    dispatchDecode v.encode = v := by
  rcases v with ⟨j, f, m, r⟩
  simp only [DispatchView.valid] at h
  simp only [dispatchDecode, DispatchView.encode, DispatchView.mk.injEq]
  omega

theorem dispatchInjective (a b : DispatchView) (ha : a.valid) (hb : b.valid)
    (eq : a.encode = b.encode) : a = b := by
  rw [← dispatchDecodeEncode a ha, ← dispatchDecodeEncode b hb, eq]

def dispatchExpected (s : ProbeSupply) : DispatchView :=
  let d := probeDebit s
  ⟨probeDispatch s,
   (if s.high > 0 ∧ d.high = 0 then 1 else 0) +
    (if (s.a > 0 ∧ d.a = 0) ∨ (s.b > 0 ∧ d.b = 0) then 2 else 0),
   (if d.phase = 2 then 1 else if d.phase = 3 then 2 else if d.phase = 8 then 4 else 0),
   (if d.phase = 8 then 1 else 0)⟩

theorem dispatchWellFormed (s : ProbeSupply) : (dispatchExpected s).valid := by
  simp only [DispatchView.valid, dispatchExpected]
  refine ⟨?_, ?_, ?_, ?_⟩
  · unfold probeDispatch
    split <;> split <;> first | omega | split <;> omega
  · split <;> split <;> omega
  · split <;> first | omega | split <;> first | omega | split <;> omega
  · split <;> omega

theorem dispatchProjects (s : ProbeSupply) : (dispatchExpected s).encode = probeCode s := by
  simp only [DispatchView.encode, dispatchExpected, probeCode]
  by_cases h : (probeDebit s).phase = 8 <;> simp only [h, if_true, if_false] <;>
    split <;> split <;> omega

theorem dispatchMatch (s : ProbeSupply) (v : DispatchView) (h : v.valid)
    (ok : v.encode = probeCode s) : v = dispatchExpected s := by
  apply dispatchInjective _ _ h (dispatchWellFormed s)
  rw [dispatchProjects, ok]

def dispatchRun : Nat → ProbeSupply → List DispatchView
  | 0, _ => []
  | n+1, s => dispatchExpected s :: dispatchRun n (probeNext s)

theorem dispatchMap (n : Nat) (s : ProbeSupply) :
    (dispatchRun n s).map DispatchView.encode = probeTrace n s := by
  induction n generalizing s with
  | zero => rfl
  | succ n ih => simp only [dispatchRun, List.map_cons, dispatchProjects, ih, probeTrace]

theorem dispatchFrameOracle (n : Nat) :
    (dispatchRun (8*n) probeInitial).map DispatchView.encode =
      (List.replicate n probeOracle).flatten := by
  rw [dispatchMap, probePeriodic]

theorem dispatchReconstruct (n : Nat) (s : ProbeSupply) :
    (probeTrace n s).map dispatchDecode = dispatchRun n s := by
  induction n generalizing s with
  | zero => rfl
  | succ n ih =>
    simp only [probeTrace, List.map_cons, dispatchRun, ih]
    rw [← dispatchProjects, dispatchDecodeEncode _ (dispatchWellFormed _)]

theorem dispatchEvidence (n : Nat) (rows : List DispatchView)
    (h : ∀ v ∈ rows, v.valid)
    (e : rows.map DispatchView.encode = (List.replicate n probeOracle).flatten) :
    rows = dispatchRun (8*n) probeInitial := by
  rw [← probePeriodic] at e
  rw [← dispatchReconstruct, ← e, List.map_map]
  symm
  exact List.map_congr_left (g := id) (fun v hv => dispatchDecodeEncode v (h v hv)) |>.trans (List.map_id _)

theorem dispatchDelta (start elapsed : Nat) (h : elapsed < 4294967296) :
    (((start + elapsed) % 4294967296) + 4294967296 - (start % 4294967296)) %
      4294967296 = elapsed := by
  omega

theorem dispatchLastByte (i : Nat) (h : i < 1024) : 32 + i * 28 + 28 ≤ 28704 := by
  omega

theorem dispatchQuotas (n : Nat) (rows : List DispatchView)
    (e : rows.map DispatchView.encode = (List.replicate n probeOracle).flatten) :
    let xs := rows.map DispatchView.encode
    probeCharge 0 xs = n*2 ∧ probeCharge 1 xs = n ∧
    probeCharge 2 xs = n*4 ∧ probeCharge 3 xs = n := by
  rw [← probePeriodic] at e
  dsimp only
  rw [e]
  exact probeQuotas n

def dispatchTally (weight : DispatchView → Nat) (rows : List DispatchView) : Nat :=
  (rows.map weight).sum

theorem dispatchSumAppend (a b : List Nat) : (a ++ b).sum = a.sum + b.sum := by
  induction a with
  | nil => simp
  | cons _ _ ih => simp [ih, Nat.add_assoc]

theorem dispatchRepeated (n : Nat) (weight : DispatchView → Nat) :
    dispatchTally weight (dispatchRun (8*n) probeInitial) =
    n * dispatchTally weight (dispatchRun 8 probeInitial) := by
  induction n with
  | zero => simp [dispatchTally, dispatchRun]
  | succ n ih =>
    rw [← dispatchReconstruct, Nat.mul_succ, Nat.add_comm, probeTraceAdd, probeEight.1,
        List.map_append, dispatchReconstruct, dispatchReconstruct]
    simp only [dispatchTally, List.map_append, dispatchSumAppend] at ih ⊢
    rw [ih, Nat.succ_mul, Nat.add_comm]

def dispatchDue (v : DispatchView) := if v.due = 0 then 0 else 1
def dispatchStopped (v : DispatchView) := if v.flags = 0 then 0 else 1

theorem dispatchCounts (n : Nat) (rows : List DispatchView)
    (h : ∀ v ∈ rows, v.valid)
    (e : rows.map DispatchView.encode = (List.replicate n probeOracle).flatten) :
    dispatchTally dispatchDue rows = n*3 ∧
    dispatchTally dispatchStopped rows = n*3 ∧
    dispatchTally DispatchView.release rows = n := by
  rw [dispatchEvidence n rows h e, dispatchRepeated, dispatchRepeated, dispatchRepeated]
  have eight :
      dispatchTally dispatchDue (dispatchRun 8 probeInitial) = 3 ∧
      dispatchTally dispatchStopped (dispatchRun 8 probeInitial) = 3 ∧
      dispatchTally DispatchView.release (dispatchRun 8 probeInitial) = 1 := by decide
  simp only [eight.1, eight.2.1, eight.2.2, Nat.mul_one, and_self]

theorem dispatchCounts1024 (rows : List DispatchView) (h : ∀ v ∈ rows, v.valid)
    (e : rows.map DispatchView.encode = (List.replicate 128 probeOracle).flatten) :
    dispatchTally dispatchDue rows = 384 ∧
    dispatchTally dispatchStopped rows = 384 ∧
    dispatchTally DispatchView.release rows = 128 :=
  dispatchCounts 128 rows h e

#print axioms dispatchOctet
#print axioms dispatchDecodeEncode
#print axioms dispatchInjective
#print axioms dispatchWellFormed
#print axioms dispatchProjects
#print axioms dispatchMatch
#print axioms dispatchMap
#print axioms dispatchFrameOracle
#print axioms dispatchReconstruct
#print axioms dispatchEvidence
#print axioms dispatchDelta
#print axioms dispatchLastByte
#print axioms dispatchQuotas
#print axioms dispatchSumAppend
#print axioms dispatchRepeated
#print axioms dispatchCounts
#print axioms dispatchCounts1024

end SS
