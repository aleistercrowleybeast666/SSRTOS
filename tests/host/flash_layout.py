"""Independently account for ARM ELF32 PT_LOAD bytes, Intel HEX data and BIN gaps."""
import struct


def check_flash(folder, flash):
    if flash.get("simulated_code_memory") or flash.get("rom_boot_image"):
        assert "elf_load_bytes" not in flash
        return
    elf = (folder / "firmware.elf").read_bytes()
    binary = (folder / "firmware.bin").read_bytes()
    base = flash["base"]
    assert elf[:6] == b"\x7fELF\1\1"
    offset, = struct.unpack_from("<I", elf, 28)
    stride, count = struct.unpack_from("<HH", elf, 42)
    covered = bytearray(len(binary))
    for i in range(count):
        kind, start, _, addr, size = struct.unpack_from("<5I", elf, offset + stride * i)
        if kind != 1 or not size:
            continue
        pos = addr - base
        assert 0 <= pos <= len(binary) - size and not any(covered[pos:pos + size])
        assert elf[start:start + size] == binary[pos:pos + size]
        covered[pos:pos + size] = b"\1" * size

    upper = 0
    for line in (folder / "firmware.hex").read_text(encoding="ascii").splitlines():
        assert line.startswith(":")
        raw = bytes.fromhex(line[1:])
        assert raw[0] + 5 == len(raw) and sum(raw) % 256 == 0
        n, local, kind = struct.unpack_from(">BHB", raw)
        data = raw[4:-1]
        if kind in (2, 4):
            upper = int.from_bytes(data, "big") << (4 if kind == 2 else 16)
        elif kind == 0:
            pos = upper + local - base
            assert 0 <= pos <= len(binary) - n
            assert covered[pos:pos + n] == b"\1" * n and binary[pos:pos + n] == data
            covered[pos:pos + n] = b"\2" * n
        else:
            assert kind in (1, 3, 5)
    payload, extra, gaps = (covered.count(i) for i in (2, 1, 0))
    assert payload == flash["programmed_bytes"] > 0
    assert extra == flash["segment_padding_bytes"] and gaps == flash["bin_gap_bytes"]
    assert payload + extra == flash["elf_load_bytes"]
    assert extra + gaps == flash["padding_bytes"]
    assert len(binary) == flash["raw_bin_bytes"]
    assert not any(value for state, value in zip(covered, binary) if state != 2)
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert f"Flash 有效内容（HEX）|{payload}|" in report
    assert f"ELF 装载共 {payload + extra} 字节，含段内填充 {extra} 字节。BIN 另外包含 {gaps} 字节" in report
