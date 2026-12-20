import SSRealtime

/- A review obligation, separate from the firmware proof bundle. Inputs/outputs
   may be complete histories. No observable is assumed to include physical
   time, faults or DMA unless an integrator explicitly models those effects. -/
namespace SS.Incremental

structure Contract (I O : Type) where
  accepts : I → Prop
  promises : I → O → Prop
  grant : Nat → Prop

variable {I O : Type}

/-- Under every old input, accept at least that input, do not weaken the
    promise and do not require any new authority. -/
structure Refines (new old : Contract I O) : Prop where
  input : ∀ i, old.accepts i → new.accepts i
  output : ∀ i o, old.accepts i → new.promises i o → old.promises i o
  rights : ∀ op, new.grant op → old.grant op

def Conforms (c : Contract I O) (behavior : I → O → Prop) (uses : Nat → Prop) : Prop :=
  (∀ i, c.accepts i → (∃ o, behavior i o) ∧ (∀ o, behavior i o → c.promises i o)) ∧
  (∀ op, uses op → c.grant op)

theorem refinesTransitive {a b c : Contract I O} (ab : Refines a b) (bc : Refines b c) :
    Refines a c where
  input i hi := ab.input i (bc.input i hi)
  output i o hi ho := bc.output i o hi (ab.output i o (bc.input i hi) ho)
  rights op h := bc.rights op (ab.rights op h)

theorem preservesOldContract {new old : Contract I O} (r : Refines new old)
    {behavior : I → O → Prop} {uses : Nat → Prop} (verified : Conforms new behavior uses) :
    Conforms old behavior uses := by
  constructor
  · intro i hi
    have proof := verified.1 i (r.input i hi)
    exact ⟨proof.1, fun o ho => r.output i o hi (proof.2 o ho)⟩
  · exact fun op h => r.rights op (verified.2 op h)

theorem coversClientInputs {new old : Contract I O} (r : Refines new old)
    {behavior : I → O → Prop} {uses : Nat → Prop} (verified : Conforms new behavior uses)
    (client : I → Prop) (safe : I → O → Prop)
    (inputs : ∀ i, client i → old.accepts i)
    (outputs : ∀ i o, client i → old.promises i o → safe i o)
    (i : I) (calls : client i) :
    (∃ o, behavior i o) ∧ ∀ o, behavior i o → safe i o := by
  have base := (preservesOldContract r verified).1 i (inputs i calls)
  exact ⟨base.1, fun o h => outputs i o calls (base.2 o h)⟩

theorem newAuthorityInvalidates {new old : Contract I O}
    (op : Nat) (uses : new.grant op) (absent : ¬ old.grant op) : ¬ Refines new old :=
  fun proof => absent (proof.rights op uses)

theorem lostInputInvalidates {new old : Contract I O} (i : I)
    (required : old.accepts i) (lost : ¬ new.accepts i) : ¬ Refines new old :=
  fun proof => lost (proof.input i required)

theorem weakerOutputInvalidates {new old : Contract I O} (i : I) (o : O)
    (required : old.accepts i) (allowed : new.promises i o) (unsafeOutput : ¬ old.promises i o) :
    ¬ Refines new old :=
  fun proof => unsafeOutput (proof.output i o required allowed)

/-- A peer consuming more service must be rechecked against the client's
    slack. The original fit premise prevents underflow from granting credit. -/
theorem peerFitsExactly (low cost peers blocked irq os extra : Nat)
    (fit : cost + peers + blocked + irq + os ≤ low) :
    cost + (peers + extra) + blocked + irq + os ≤ low ↔
    extra ≤ low - (cost + peers + blocked + irq + os) := by
  omega

theorem peerDeadline (f d low cost peers blocked irq os extra : Nat) (ws : RtWindows)
    (checked : rtFloor f d low ws = true)
    (fit : cost + peers + blocked + irq + os ≤ low)
    (room : extra ≤ low - (cost + peers + blocked + irq + os))
    (phase actual : Nat) (xs : List RtSlot)
    (start : phase < f) (length : xs.length = d)
    (trace : RtTrace f ws phase actual xs)
    (wcet : actual ≤ cost) (interference : xs.count .peer ≤ peers + extra)
    (blocking : xs.count .blocked ≤ blocked) (interrupts : xs.count .irq ≤ irq)
    (overhead : xs.count .os ≤ os) : rtRun actual xs = 0 :=
  rtDeadline f d low cost (peers + extra) blocked irq os ws checked
    ((peerFitsExactly low cost peers blocked irq os extra fit).mpr room)
    phase actual xs start length trace wcet interference blocking interrupts overhead

-- These constants are checked against examples/realtime/system.toml on replay.
def windows : RtWindows := [(0,8),(18,28),(35,39)]
def sample (n : Nat) : RtTask := ⟨0,2,40,40,30,6,n⟩
def adjust (n : Nat) : RtTask := ⟨1,4,40,40,32,8,n⟩
def tasks (x y : Nat) := [sample x, adjust y]
def high (x y : Nat) := rtChecked 40 40 16 1 1 1 12 28 windows (tasks x y) (sample x)
def low (x y : Nat) := rtChecked 40 40 16 1 1 1 14 8 windows (tasks x y) (adjust y)

theorem localPassCanLosePeer : high 3 6 = true ∧ low 3 6 = true ∧
    high 4 6 = true ∧ low 4 6 = false := by decide

theorem compensatedExample : RtGuarantee 40 40 16 1 1 1 12 28 windows (tasks 4 5) (sample 4)
    ∧ RtGuarantee 40 40 16 1 1 1 14 8 windows (tasks 4 5) (adjust 5) :=
  ⟨rtSound _ _ _ _ _ _ _ _ _ _ _ (by decide), rtSound _ _ _ _ _ _ _ _ _ _ _ (by decide)⟩

#print axioms refinesTransitive
#print axioms preservesOldContract
#print axioms coversClientInputs
#print axioms newAuthorityInvalidates
#print axioms lostInputInvalidates
#print axioms weakerOutputInvalidates
#print axioms peerFitsExactly
#print axioms peerDeadline
#print axioms localPassCanLosePeer
#print axioms compensatedExample

def grid : IO Unit := do
  for i in [:6] do
    for j in [:8] do
      let x := i+1
      let y := j+1
      IO.println s!"GRID {x} {y} {high x y} {low x y}"

end SS.Incremental

def main : IO Unit := SS.Incremental.grid
