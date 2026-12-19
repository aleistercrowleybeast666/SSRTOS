import Std

/-! Abstract byte ring and length-prefixed message properties. The transfer
    splits into at most two non-overlapping ranges. One successful SVC is
    one serialized operation. The model does not assume hardware timing. -/
namespace SS

theorem ringTwoSpans (pos n cap : Nat) (inBounds : pos < cap) (fits : n ≤ cap) :
    let first := min n (cap-pos)
    let second := n-first
    first + second = n ∧ pos + first ≤ cap ∧ second ≤ pos := by
  simp only
  omega

theorem ringPartialSend (used n cap : Nat) (ok : used ≤ cap) :
    let sent := min n (cap-used)
    used + sent ≤ cap ∧ sent ≤ n ∧ (0 < n → (sent = 0 ↔ used = cap)) := by
  simp only
  omega

theorem ringPartialRead (used n cap : Nat) (ok : used ≤ cap) :
    let got := min n used
    used - got + got = used ∧ got ≤ cap ∧ got ≤ n ∧
      (0 < n → (got = 0 ↔ used = 0)) := by
  simp only
  omega

def wireFrame (data : List Nat) : List Nat :=
  data.length % 256 :: data.length / 256 :: data

def wireLength (lo hi : Nat) : Nat := lo + hi * 256

theorem wireHeader (n : Nat) (small : n ≤ 65535) :
    n % 256 < 256 ∧ n / 256 < 256 ∧ wireLength (n%256) (n/256) = n := by
  unfold wireLength
  omega

inductive FrameRead where
  | invalid
  | short (required : Nat)
  | delivered (data : List Nat)
  deriving DecidableEq

/-- Invalid or undersized reads leave the FIFO and destination untouched. -/
def frameRead (wire : List Nat) (size : Nat) : FrameRead × List Nat :=
  match wire with
  | lo :: hi :: rest =>
    let n := wireLength lo hi
    if n = 0 ∨ rest.length < n then (.invalid, wire)
    else if size < n then (.short n, wire)
    else (.delivered (rest.take n), rest.drop n)
  | _ => (.invalid, wire)

theorem frameReadExact (data after : List Nat) (size : Nat)
    (ok : 0 < data.length) (small : data.length ≤ 256) (fits : data.length ≤ size) :
    frameRead (wireFrame data ++ after) size = (.delivered data, after) := by
  have hdr := (wireHeader data.length (by omega)).2.2
  simp [wireFrame, frameRead, hdr, Nat.ne_of_gt ok, Nat.not_lt.mpr fits]

theorem frameRetry (data after : List Nat) (size : Nat)
    (small : data.length ≤ 256) (short : size < data.length) :
    frameRead (wireFrame data ++ after) size =
      (.short data.length, wireFrame data ++ after) := by
  have hdr := (wireHeader data.length (by omega)).2.2
  simp [wireFrame, frameRead, hdr, show data.length ≠ 0 by omega, short]

theorem frameMalformed (lo hi : Nat) (rest : List Nat) (size : Nat)
    (bad : wireLength lo hi = 0 ∨ rest.length < wireLength lo hi) :
    frameRead (lo :: hi :: rest) size = (.invalid, lo :: hi :: rest) := by
  simp only [frameRead, if_pos bad]

theorem frameAppendBound (wire data : List Nat) (capacity : Nat)
    (used : wire.length ≤ capacity) (room : data.length + 2 ≤ capacity - wire.length) :
    (wire ++ wireFrame data).length ≤ capacity := by
  simp [wireFrame]
  omega

def waitMask (ready : Nat → Bool) : List Nat → Nat
  | [] => 0
  | i :: rest => (if ready i then 1 else 0) + 2 * waitMask ready rest

theorem waitMaskWidth (ready : Nat → Bool) (members : List Nat) :
    waitMask ready members < 2 ^ members.length := by
  induction members with
  | nil => simp [waitMask]
  | cons i xs ih =>
    rw [List.length_cons, Nat.pow_succ, waitMask]
    split <;> omega

theorem waitMaskBit (ready : Nat → Bool) (members : List Nat) (k : Nat)
    (inside : k < members.length) :
    (waitMask ready members / 2^k) % 2 = if ready members[k] then 1 else 0 := by
  induction members generalizing k with
  | nil => simp at inside
  | cons i xs ih =>
    cases k with
    | zero =>
      simp only [waitMask, List.getElem_cons_zero, Nat.pow_zero, Nat.div_one]
      split <;> omega
    | succ k =>
      have ok : k < xs.length := by simpa using inside
      rw [List.getElem_cons_succ, Nat.pow_succ', ← Nat.div_div_eq_div_mul]
      have rest : waitMask ready (i::xs) / 2 = waitMask ready xs := by
        rw [waitMask]
        split <;> omega
      rw [rest]
      exact ih k ok

theorem waitMaskFitsWord (ready : Nat → Bool) (members : List Nat) (limit : members.length ≤ 32) :
    waitMask ready members < 4294967296 := by
  have cap : 2 ^ members.length ≤ 2 ^ 32 := Nat.pow_le_pow_right (by decide) limit
  exact Nat.lt_of_lt_of_le (waitMaskWidth ready members) cap

#print axioms ringTwoSpans
#print axioms ringPartialSend
#print axioms ringPartialRead
#print axioms wireHeader
#print axioms frameReadExact
#print axioms frameRetry
#print axioms frameMalformed
#print axioms frameAppendBound
#print axioms waitMaskWidth
#print axioms waitMaskBit
#print axioms waitMaskFitsWord

end SS
