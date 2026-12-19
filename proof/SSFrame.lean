import Std

/-! Cortex-M exception context. One domain, basic or scalar-FP extended
    exception, eager FP stacking, aligned PSP, descending thread stack.
    The byte address model is mathematical. The register sequences and memory
    bounds correspond to frame.rs and entry.S, not to compiled instructions. -/
namespace SS

def ctxSW (fp : Bool) : Nat := if fp then 100 else 36
def ctxHW (fp : Bool) : Nat := if fp then 104 else 32
def ctxCode (fp : Bool) : Nat := if fp then 0xffffffed else 0xfffffffd

def ctxDecode (value : Nat) : Option Bool :=
  if value = 0xfffffffd then some false else
  if value = 0xffffffed then some true else none

theorem ctxReturn (value : Nat) (fp : Bool) :
    ctxDecode value = some fp ↔ value = ctxCode fp := by
  cases fp <;> unfold ctxDecode ctxCode <;> split <;> simp_all
  all_goals split <;> simp_all

/-- The two nested lower-bound checks are evaluated before reading the frame.
    They reject subtraction underflow, including the subtraction of low. -/
def ctxArea (fp : Bool) (low high psp reserve : Nat) : Bool :=
  decide (psp % 8 = 0 ∧ ctxSW fp ≤ psp ∧ low ≤ psp - ctxSW fp ∧
    reserve ≤ psp - ctxSW fp - low ∧ psp ≤ high ∧ ctxHW fp ≤ high - psp)

theorem ctxAreaExact (fp : Bool) (low high psp reserve : Nat) :
    ctxArea fp low high psp reserve = true ↔
    psp % 8 = 0 ∧ low + reserve + ctxSW fp ≤ psp ∧ psp + ctxHW fp ≤ high := by
  simp only [ctxArea, decide_eq_true_eq]
  omega

theorem ctxReadBeforePadding (fp : Bool) (low high psp reserve : Nat)
    (h : ctxArea fp low high psp reserve = true) :
    low + reserve ≤ psp - ctxSW fp ∧ psp + 32 ≤ high := by
  rw [ctxAreaExact] at h
  cases fp <;> simp [ctxSW, ctxHW] at h ⊢ <;> omega

def ctxRestorable (fp : Bool) (low high psp reserve pad : Nat) : Bool :=
  ctxArea fp low high psp reserve && decide (pad ≤ 1 ∧ ctxHW fp + 4*pad ≤ high - psp)

theorem ctxBounds (fp : Bool) (low high psp reserve pad : Nat)
    (h : ctxRestorable fp low high psp reserve pad = true)
    (addr : high < 4294967296) :
    low + reserve ≤ psp - ctxSW fp ∧ psp - ctxSW fp + ctxSW fp = psp ∧
    psp + ctxHW fp + pad*4 ≤ high ∧ psp + ctxHW fp + pad*4 < 4294967296 ∧
    psp % 8 = 0 ∧ pad ≤ 1 := by
  simp only [ctxRestorable, Bool.and_eq_true, ctxAreaExact, decide_eq_true_eq] at h
  omega

theorem ctxWord (fp : Bool) (low high psp reserve pad i : Nat)
    (ok : ctxRestorable fp low high psp reserve pad = true)
    (word : 4*i + 4 ≤ ctxSW fp + ctxHW fp) :
    low + reserve ≤ psp - ctxSW fp + 4*i ∧
    psp - ctxSW fp + 4*i + 4 ≤ high := by
  simp only [ctxRestorable, Bool.and_eq_true, ctxAreaExact, decide_eq_true_eq] at ok
  omega

theorem ctxPaddingRejected (fp : Bool) (low high psp reserve : Nat)
    (edge : high = psp + ctxHW fp) :
    ctxRestorable fp low high psp reserve 1 = false := by
  have bad : ¬(1 ≤ 1 ∧ ctxHW fp + 4*1 ≤ high - psp) := by omega
  simp only [ctxRestorable,decide_eq_false bad,Bool.and_false]

theorem ctxSufficient (fp : Bool) (low high psp reserve used pad : Nat)
    (aligned : psp % 8 = 0) (padding : pad ≤ 1)
    (shape : psp + ctxHW fp + pad*4 + used = high)
    (space : low + reserve + used + (if fp then 208 else 72) ≤ high) :
    ctxRestorable fp low high psp reserve pad = true := by
  simp only [ctxRestorable,Bool.and_eq_true,ctxAreaExact,decide_eq_true_eq]
  cases fp <;> simp [ctxSW,ctxHW] at shape space ⊢ <;> omega

structure CtxImage where
  callee : List Nat
  exc : Nat
  upper : List Nat
  basic : List Nat
  lower : List Nat

def CtxImage.fits (s : CtxImage) (fp : Bool) : Prop :=
  s.callee.length = 8 ∧ s.exc = ctxCode fp ∧ s.upper.length = (if fp then 16 else 0) ∧
  s.basic.length = 8 ∧ s.lower.length = (if fp then 18 else 0)

def CtxImage.saved (s : CtxImage) : List Nat :=
  s.callee ++ ([s.exc] ++ (s.upper ++ (s.basic ++ s.lower)))

def ctxRestore (fp : Bool) (xs : List Nat) : CtxImage :=
  let ys := xs.drop 8
  let zs := ys.drop 1
  let hardware := zs.drop (if fp then 16 else 0)
  ⟨xs.take 8, ys.headD 0, zs.take (if fp then 16 else 0), hardware.take 8, hardware.drop 8⟩

theorem ctxSavedSize (s : CtxImage) (fp : Bool) (valid : s.fits fp) :
    s.saved.length * 4 = ctxSW fp + ctxHW fp := by
  rcases valid with ⟨a,_,b,c,d⟩
  cases fp <;> simp [CtxImage.saved,ctxSW,ctxHW,a,b,c,d]

theorem ctxRoundTrip (s : CtxImage) (fp : Bool) (valid : s.fits fp) :
    ctxRestore fp s.saved = s := by
  rcases valid with ⟨a,_,b,c,_⟩
  simp only [ctxRestore,CtxImage.saved]
  rw [← a, List.take_left, List.drop_left]
  simp only [List.singleton_append, List.headD_cons,List.drop_succ_cons,List.drop_zero]
  rw [← b, List.take_left,List.drop_left,a,← c,List.take_left,List.drop_left]

theorem ctxInjective (a b : CtxImage) (fp : Bool) (x : a.fits fp) (y : b.fits fp)
    (same : a.saved = b.saved) : a = b := by
  calc
    a = ctxRestore fp a.saved := (ctxRoundTrip a fp x).symm
    _ = ctxRestore fp b.saved := by rw [same]
    _ = b := ctxRoundTrip b fp y

/-- Addresses for ctxWrite and ctxRead are word indices. -/
def ctxWrite (mem : Nat → Nat) (base : Nat) (data : List Nat) : Nat → Nat :=
  fun addr => if base ≤ addr ∧ addr < base + data.length
              then data[addr-base]?.getD 0 else mem addr

theorem ctxOtherStack (mem : Nat → Nat) (base addr : Nat) (data : List Nat)
    (away : addr < base ∨ base + data.length ≤ addr) :
    ctxWrite mem base data addr = mem addr := by
  unfold ctxWrite
  split <;> first | omega | rfl

theorem ctxPreserve (mem : Nat → Nat) (base i : Nat) (data : List Nat)
    (inside : i < data.length) : ctxWrite mem base data (base+i) = data[i] := by
  unfold ctxWrite
  have bound : base ≤ base+i ∧ base+i < base + data.length := by omega
  simp [bound, Nat.add_sub_cancel_left, List.getElem?_eq_getElem inside]

def ctxRead (mem : Nat → Nat) (base count : Nat) : List Nat :=
  List.ofFn (fun i : Fin count => mem (base+i.val))

theorem ctxReadAfterWrite (mem : Nat → Nat) (base : Nat) (words : List Nat) :
    ctxRead (ctxWrite mem base words) base words.length = words := by
  apply List.ext_getElem
  · simp [ctxRead]
  · intro i _ hi
    simp [ctxRead,ctxPreserve mem base i words hi]

theorem ctxResume (mem : Nat → Nat) (base : Nat) (s : CtxImage) (fp : Bool)
    (valid : s.fits fp) :
    ctxRestore fp (ctxRead (ctxWrite mem base s.saved) base s.saved.length) = s := by
  rw [ctxReadAfterWrite]
  exact ctxRoundTrip s fp valid

theorem ctxTwoStacks (mem : Nat → Nat) (base other : Nat) (s : CtxImage) (fp : Bool)
    (valid : s.fits fp) (data : List Nat)
    (away : base + s.saved.length ≤ other ∨ other + data.length ≤ base) :
    ctxRestore fp (ctxRead (ctxWrite (ctxWrite mem base s.saved) other data)
      base s.saved.length) = s := by
  have eq : ctxRead (ctxWrite (ctxWrite mem base s.saved) other data) base s.saved.length =
      ctxRead (ctxWrite mem base s.saved) base s.saved.length := by
    unfold ctxRead
    congr 1
    funext i
    apply ctxOtherStack
    have h := i.isLt
    omega
  rw [eq]
  exact ctxResume mem base s fp valid

/-- The build supplies the exact MPU slot addresses. The conclusion is
    conditional on real user code staying inside the computed usable space. -/
def CtxProvision (low high headroom : Nat) (allowFp : Bool) : Prop :=
  high < 4294967296 ∧ low % 32 = 0 ∧ high % 8 = 0 ∧
  low + 32 + headroom + (if allowFp then 208 else 72) = high ∧
  (∀ psp used pad fp, used ≤ headroom → (fp = true → allowFp = true) →
    psp % 8 = 0 → pad ≤ 1 → psp + ctxHW fp + pad*4 + used = high →
    ctxRestorable fp low high psp 32 pad = true)

theorem ctxProvisionSound (low high headroom : Nat) (allowFp : Bool)
    (h : high < 4294967296 ∧ low % 32 = 0 ∧ high % 8 = 0 ∧
      low + 32 + headroom + (if allowFp then 208 else 72) = high) :
    CtxProvision low high headroom allowFp := by
  refine ⟨h.1,h.2.1,h.2.2.1,h.2.2.2,?_⟩
  intro psp used pad fp usage enabled aligned padding shape
  apply ctxSufficient fp low high psp 32 used pad aligned padding shape
  cases allowFp <;> cases fp <;> simp at h enabled ⊢ <;> omega

#print axioms ctxReturn
#print axioms ctxAreaExact
#print axioms ctxReadBeforePadding
#print axioms ctxBounds
#print axioms ctxWord
#print axioms ctxPaddingRejected
#print axioms ctxSufficient
#print axioms ctxSavedSize
#print axioms ctxRoundTrip
#print axioms ctxInjective
#print axioms ctxOtherStack
#print axioms ctxPreserve
#print axioms ctxReadAfterWrite
#print axioms ctxResume
#print axioms ctxTwoStacks
#print axioms ctxProvisionSound

end SS
