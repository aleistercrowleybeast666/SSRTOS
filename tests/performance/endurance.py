"""Strict, independent follow-up to the interrupted STM32H743 run."""
import argparse
from copy import deepcopy

from soak_report import records, validate, gaps, stamp, require, ROOT

BOARD = "h743zi"
DOC = ROOT / "docs/ENDURANCE.md"


def evaluate(minimum=0):
    first = records(BOARD)
    baseline = validate(BOARD, first, gaps(BOARD))
    samples = records(BOARD, "endurance")
    rows = validate(BOARD, samples, campaign="endurance")
    image = samples[0][1]["program"]
    require(stamp(image) > stamp(first[-1][1]["observation"]) and len(set(r[3] for r in baseline)) > 1,
            "not a fresh run after the recorded interruption")
    require(rows[-1][4] >= minimum, "observation interval has not been reached")
    wrong = deepcopy(samples)
    wrong[-1][1]["observation"]["snapshots"] = wrong[0][1]["observation"]["snapshots"]
    mixed = deepcopy(samples)
    mixed[-1][1]["program"] = first[0][1]["program"]
    for bad in (samples[:1], first, samples[:1]+first[1:2], wrong, mixed,
                samples[:1]+list(reversed(samples))):
        try:
            validate(BOARD, bad, campaign="endurance")
        except ValueError:
            continue
        raise AssertionError("accepted mixed, short or discontinuous run")
    return image, rows


def render(image, rows):
    span = rows[-1][4]
    entries = [
        "# STM32H743ZIT6 独立复测", "",
        "首次三板测试出现过一次[计数回退](SOAK.md)，无法定位原因。复测从重新烧录起计时，"
        "不延长首次测试的任何一段。沿用相同的无引脚浮点抢占和 IPC 自检，每毫秒一个节拍。"
        "每次观测均用 SWD 在线比对已烧录的 ELF 段，不停核取两组样本。", "",
        f"烧录记录 {image['observed_utc']}，镜像摘要前缀 `{image['elf'][:16]}`。"
        f"截至最后一次观测，经过 {span//3600} 小时 {span//60%60} 分 {span%60} 秒，"
        f"最后一次完整提交为 {rows[-1][6]:,} 轮。各次计数符合连续进度检查。", "",
        "| 观测记录 UTC | 烧录后秒数 | 节拍 | 完整轮次 | 低优先级工作计数 |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, timestamp, duration, _, _, ticks, completed, work in rows:
        entries.append(f"| [{timestamp}](../tests/hardware/results/{name}) | {duration:,} | "
                       f"{ticks:,} | {completed:,} | {work:,} |")
    entries.extend(["", "## 复核", "",
                    "`python tests/performance/endurance.py --check` 对每个时间点检查计数关系、时间间隔、"
                    "镜像、目标和一致性标志。加上 `--hours 12` 可要求至少十二小时。"
                    "复测不接受任何分段豁免。两次读取之间的所有指令没有被连续记录，"
                    "观测不等同于证明不会复位、失效率为零或所有任务都满足时限。"])
    return "\n".join(entries) + "\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--check", action="store_true")
    cli.add_argument("--hours", type=int, default=0)
    args = cli.parse_args()
    require(0 <= args.hours <= 24 * 30, "invalid required observation interval")
    image, rows = evaluate(3600 * args.hours)
    doc = render(image, rows)
    if args.check:
        require(DOC.read_text(encoding="utf-8") == doc, "endurance document is stale")
    else:
        DOC.write_text(doc, encoding="utf-8", newline="\n")
    print(f"PASS STM32H743ZIT6 independent run, {len(rows)} records, {rows[-1][4]} seconds, 6 controls")


if __name__ == "__main__":
    main()
