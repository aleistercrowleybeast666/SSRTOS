import SSAssurance

open SS SS.Assurance

def phaseCode : Phase → Nat
  | .stopped => 0
  | .starting => 1
  | .running => 2
  | .paused => 3
  | .stopping => 4
  | .faulted => 5

def resultCode : Result → Nat
  | .ok => 0
  | .state => 1
  | .busy => 2

def main : IO Unit := do
  let phases : List Phase := [.stopped, .starting, .running, .paused, .stopping, .faulted]
  let actions : List Action := [.start, .pause, .resume, .stop, .restart]
  for p in phases do
    for (a, index) in actions.zipIdx do
      for mask in [:16] do
        let h : Hazards := ⟨mask.testBit 0, mask.testBit 1, mask.testBit 2, mask.testBit 3⟩
        let (r, q) := beginChecked p a h
        IO.println s!"LIFE {phaseCode p} {index} {mask} {resultCode r} {phaseCode q}"
  let counts := (List.range 257).map counter
  for limit in [:256] do
    for (c, prior) in counts.zipIdx do
      IO.println s!"RETRY {limit} {prior} {(retry c limit).toNat}"
