"""Only the RAM exception, RAM budget and read-only NOR test profiles are admitted."""
from alpha_support import describe, require, receipt, read, RECORDS, check_receipt
import capture
import dual
import media

PLAN = {"f407ve": "exception", "g474rc": "budget", "h743zi": "h743_nor"}


def fixture(board):
    case = PLAN[board]
    return describe(media.make, case) if case == "h743_nor" else describe(dual.make, board, case)


def validate(board, obs):
    require(obs["matching_halted_copies"] == 2 and obs["profile"] == PLAN[board],
            "snapshot or scenario mismatch")
    magic, first, n, tick, done, errors, logs, faults, saved, last = obs["words"]
    require(magic == 0x53534432 and first == last == n and n >= 24
            and 60 * (n - 1) <= tick < 60 * n and logs == n - 1, "missing control or independent log")
    if board == "h743zi":
        require(done >= 128 and not (errors or faults or saved), "missing blank 4096-byte read")
    else:
        require(done >= n - 11 and 1 <= errors <= 6 and faults == saved == 1, "isolated recovery")


def acquire(board, project, serial, program):
    evidence = fixture(board)
    meta, raw, _ = capture.halted(project, evidence, serial, program, "control", "s_bench_report", 40)
    meta.update(profile=PLAN[board], words=capture.words(raw))
    print(board, meta["words"], "CFSR", meta["cfsr"], flush=True)
    validate(board, meta)
    meta["result"] = "PASS"
    row = receipt(program, project, meta)
    check_receipt(row, evidence)
    return row


def check(rows):
    require(set(rows) == set(PLAN), "missing storage board")
    for board, row in rows.items():
        obs = check_receipt(row, fixture(board))
        validate(board, obs)
        print(board, obs["profile"], obs["words"][2:-1], row["image"]["flash"], row["image"]["ram"])


if __name__ == "__main__":
    check(read(RECORDS / "storage-boards.json"))
