import SSReady

/-! Executable test grid. This file is not part of the proof. -/
open SS

def base (k t : Nat) : Nat :=
  if k = 31 then 31
  else if k = 63 then t
  else if k % 4 = 0 then (3*t+k)%5 else (19*t+3*k)%32

def effective (k n t : Nat) : Nat :=
  if n ≠ 32 ∧ (t+k)%7 = 0 then base k t / 2 else base k t

def permitted (k i : Nat) : ReadyWord :=
  if k = 63 ∧ i ≥ 32 then rqBit (i - 32)
  else match i%8 with
  | 0 => 0#32
  | 1 => BitVec.allOnes 32
  | 2 | 3 => rqBit ((7*i+k)%32)
  | _ => BitVec.ofNat 32 (k*1030513 + i*317821793)

def fixture (k i : Nat) : String := Id.run do
  let n := 1+k%32
  let ids := (List.range 32).map fun j => (j*13+k*7)%32
  let live := ids.filter fun t =>
    decide (t < n ∧ (n = 32 ∨ ((k+7*t)%9 ≠ 4 ∧ (k+7*t)%9 ≠ 6)))
  let running := (5*i+k)%n
  let old := if i%4 ≠ 0 ∧ running ∈ live then some (effective k n running, running) else none
  let threshold := if (running+k)%3 = 0 then 0 else base k running
  let rotate := decide (i%2 = 1)
  let queue := if rotate && old.isSome then live.erase running ++ [running] else live
  let lanes : RqLanes := fun p => queue.filter fun t => effective k n t == p
  let x := live.foldl (fun word t => word ||| rqBit (effective k n t)) (0#32)
  let mask := permitted k i
  let levels := rqLevels x 32
  let best := rqWalk n mask lanes levels
  let final := rqAdjust mask old threshold rotate best
  let probes := rqProbes n mask lanes levels
  let tid := fun candidate : Option (Nat × Nat) => (candidate.map Prod.snd).getD 255
  return s!"RQ1 {k} {i} {n} {x.toNat} {mask.toNat} {tid old} {rotate.toNat} {tid final} {tid best} {probes.1} {probes.2}"

def testGrid : IO Unit := do
  for k in [:64] do
    for i in [:64] do
      IO.println (fixture k i)

#eval testGrid
