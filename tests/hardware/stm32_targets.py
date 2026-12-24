"""Reviewed probe IDs and memory sizes. Consume the SDK ordering rules, never a board-supplied ID."""
from pathlib import Path
import tomllib


def profiles(device):
    data=tomllib.loads((Path(__file__).resolve().parents[2]/"platform/stm32/variants.toml").read_text("utf-8"))
    sizes=data.pop("flash_kib")
    targets={}
    for key,rule in data.items():
        for pkg in rule["packages"]:
            for density in rule["densities"]:
                part="STM32"+key.upper()+pkg[0]+density+(pkg[1:] or "T")+"6"
                size=sizes[density]
                if key in ("f401","f411","f405","f407","f415","f417"):
                    # RM0368, RM0383 and RM0090 DBGMCU_IDCODE. Only the family,
                    # Cortex-M part and nominal capacity can be checked this way.
                    code={"f401":0x423 if density in "BC" else 0x433,"f411":0x431}.get(key,0x413)
                    d=device("stm32f4x",0xc24,code,size,0x1fff7a22,0x40023808,12,0,0x20000000)
                elif key in ("c031","c071","g071"):
                    # RM0490 / RM0444. CPU ID, die and density, never the PCB.
                    code={"c031":0x453,"c071":0x493,"g071":0x460}[key]
                    d=device("stm32g0x" if key=="g071" else "stm32c0x",0xc60,code,size,
                             0x1fff75e0 if key=="g071" else 0x1fff75a0,0x40021008,0x38,0,0x20000000)
                elif rule.get("adapter",rule.get("extends"))=="g474":
                    category=rule.get("g4_category",3)
                    code={2:0x468,3:0x469,4:0x479}[category]
                    d=device("stm32g4x",0xc24,code,size,0x1fff75e0,0x40021008,12,4,0x20000000,
                             rule["total_kib"] if "ccm_alias" in rule else 96)
                elif key in ("h742","h743","h750","h753"):
                    # The G part links to the first 1 MiB only. Do not assume a second bank.
                    d=device("stm32h7x_dual_bank" if size==2048 else "stm32h7x",0xc27,0x450,
                             size,0x1ff1e880,0x58024410,56,0,0x24000000,
                             rule.get("banks_kib",{}).get("Main",512))
                elif key=="f103" and density in "8B":
                    d=device("stm32f1x",0xc23,0x410,size,0x1ffff7e0,0x40021004,12,0,0x20000000)
                else:
                    continue
                if part in targets or not 0<size<=2048:
                    raise ValueError("ambiguous probe profile "+part)
                targets[part]=d
    return targets
