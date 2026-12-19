"""Recheck the exhaustive IPC build table and write a compact summary."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "tests/performance/results/ipc-combinations.json"
REPORT = ROOT / "docs/IPC_SIZE.md"


def summarize(data):
    assert data["target"]=="STM32F407VET6" and data["simulation"] and not data["hardware"]
    assert data["opt"]=="s" and data["lto"]
    labels = ["Semaphore","Mutex","Queue","Event","Stream","Message","WaitSet","Pool"]
    assert data["bits_lsb_first"] == labels
    rows = {int(r["mask"], 2):r for r in data["cases"]}
    assert len(rows)==len(data["cases"])==253
    assert set(rows)==set(range(1,256))-{64,66}
    for mask,row in rows.items():
        # The measured target uses four-byte alignment. Queue contains two
        # words. Ring capacities are two and five. One pool block is 4 B.
        fixed=sum(size for bit,size in enumerate([4,8,16,4,10,13,0,20]) if mask&(1<<bit))
        assert row["kernel_ipc_bytes"]==(fixed+3)//4*4,(mask,row)
        assert row["pool_payload"]==4*bool(mask&128)
        assert row["wait_sources"]==((mask & 0xbd).bit_count() if mask&64 else 0)
        assert 0<row["flash_bytes"]<=131072 and 0<row["ram_bytes"]<=131072
    result = ["# 应用内 IPC 的裁剪检查","",
              "STM32F407VET6 配置，QEMU 使用 F405 代理。以下是仿真映像的实际编译结果，"
              "包括自检程序和仿真入口。使用尺寸优化和 LTO，单一 C 线程的应用栈为 1536 B。","",
              "每一行都检查了应有和不应有的 ABI 符号、运行状态、载荷和等待源数量。"
              "空集由 Minimal 单独覆盖。WaitSet 单独使用或仅配合互斥锁时没有可读源，"
              "余下 253 种组合全部执行。测试中队列深度 2，流 2 B，消息 5 B，池中有一个 4 B 的块。","",
              "|组合|已编程 Flash|总 RAM|内核 IPC|块载荷|等待源个数|",
              "|---|---:|---:|---:|---:|---:|"]
    for m in [1,2,4,8,16,32,128,65,192,63,127,191,255]:
        row=rows[m]
        names=" + ".join(name for i,name in enumerate(labels) if m&(1<<i))
        if m==255:
            names="全部八类"
        result.append(f"|{names}|{row['flash_bytes']}|{row['ram_bytes']}|{row['kernel_ipc_bytes']}|"
                      f"{row['pool_payload']}|{row['wait_sources']}|")
    result.extend(["","单位为字节。内核 IPC 包含队列和环形缓冲的载荷及块池控制信息。"
                   "池数据位于应用可写存储内。后两项内存已经计入总 RAM，不可再相加。"
                   "不同组执行的自检逻辑不同，Flash 差值不足以代表单个系统调用的独立成本。","",
                   "[全部输入组合和结果](../tests/performance/results/ipc-combinations.json)","",
                   "复现时在已设置工具路径的仓库根目录运行。","",
                   "```powershell",
                   "python tests/host/ipc_matrix.py --all --jobs 2 --output tests/performance/results/ipc-combinations.json",
                   "python tests/performance/ipc_report.py --check",
                   "```",""])
    return "\n".join(result)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        raise SystemExit("Enable assertions")
    report=summarize(json.loads(SOURCE.read_bytes()))
    if args.check:
        if REPORT.read_text(encoding="utf-8")!=report:
            raise SystemExit("IPC size summary is stale")
    else:
        REPORT.write_text(report,encoding="utf-8",newline="\n")
    print("PASS IPC payload, target layout and 253 legal configurations")
