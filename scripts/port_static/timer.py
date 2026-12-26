"""Cross-check register arithmetic, priority and compare arming before target use."""
from . import require
from .source import attrs, compact, field, item, number, require_sequence, single, text, walk


def constants(timer, line):
    alt = line in (15, 27, 28, 41, 45)
    values={"u32::MAX":0xffffffff}
    blocks=[n for n in timer.named_children if n.type=="mod_item" and text(field(n,"name"))=="wiring"]
    require([attrs(n) for n in blocks]==[['#[cfg(not(feature="budget-tim2"))]'],['#[cfg(feature="budget-tim2")]']],
            "invalid budget wiring choice")
    require("usewiring::*;" in compact(timer),"missing budget wiring")
    expected_lines = ([(15,'#[cfg(ss_budget_irq="15")]'), (27,'#[cfg(ss_budget_irq="27")]'), (41,'#[cfg(ss_budget_irq="41")]'), (45,'#[cfg(ss_budget_irq="45")]'),
        (28,'#[cfg(not(any(ss_budget_irq="15",ss_budget_irq="27",ss_budget_irq="41",ss_budget_irq="45")))]')] if alt else
        [(46,'#[cfg(ss_budget_irq="46")]'), (54,'#[cfg(ss_budget_irq="54")]'),
         (50,'#[cfg(not(any(ss_budget_irq="46",ss_budget_irq="54")))]')])
    found = []
    for scope in (field(blocks[int(alt)],"body"),timer):
        for node in scope.named_children:
            if node.type=="const_item":
                name=text(field(node,"name"))
                if name == "LINE":
                    n = number(field(node, "value"))
                    found.append((n, single(attrs(node), "IRQ selection")))
                    if n == line:
                        values[name] = n
                    continue
                require(name not in values and not attrs(node),"unexpected timer constant")
                values[name]=number(field(node,"value"),values)
    require(found == expected_lines, "unreviewed budget timer IRQ mapping")
    target="TIM2" if alt else "TIM5"
    base=0x40000000 if alt else 0x40000c00
    expected={"BASE":base,"CR1":base,"DIER":base+0xc,"SR":base+0x10,
              "CNT":base+0x24,"CCR1":base+0x34,"CC1":2}
    if alt:
        offset = 4*(line//32)
        expected.update(GATE=1,ISER=0xe000e100+offset,ISPR=0xe000e200+offset,
                        ICPR=0xe000e280+offset,IPR=0xe000e400+line,IRQ=1<<(line%32))
    else:
        expected.update(GATE=8,ISER=0xe000e104,ISPR=0xe000e204,ICPR=0xe000e284,IPR=0xe000e400+line,IRQ=1<<(line-32))
    for name,want in expected.items():
        require(values.get(name)==want,f"{target} {name}: expected {want:#x}")
    return values


def clocks(tree, timer):
    cfg = tree("arch/arm/quota.rs")
    variants = [(attrs(n), compact(field(n, "value"))) for n in walk(cfg, "const_item")
                if compact(field(n, "name")) == "CLOCK"]
    names = ("f407", "g474", "h743")
    selectors = [([f"#[cfg(ss_{driver})]"], f"Clock::{driver.upper()}") for driver in names]
    selectors.append((["#[cfg(any(ss_v6m,ss_v7m,ss_v7em,ss_v8m))]"], "super::RESET_COMPARE"))
    require(variants == selectors and "staticCOMPARE:[u32;8]=CLOCK.binding();" in compact(cfg),
            "Cortex-M clock selector mismatch")
    addresses = {}
    for driver in names:
        source = tree(f"platform/stm32/src/{driver}.rs")
        rcc = item(source, "RCC", "const_item")
        require(compact(field(rcc, "value")) == "chip::RCC", "RCC must use reviewed silicon descriptor")
        alias = single((n for n in walk(source, "use_as_clause")
                        if compact(field(n, "alias")) == "chip"), "silicon alias")
        require(compact(field(alias, "path")) == f"silicon::{driver}", "wrong silicon module")
        module = item(tree("platform/stm32/src/silicon.rs"), driver, "mod_item")
        actual = item(module, "RCC", "const_item")
        addresses[f"{driver}::RCC"] = number(field(actual, "value"))
    banks = {}
    for arm in walk(item(timer, "registers"), "match_arm"):
        key = compact(field(arm, "pattern"))
        banks[key] = tuple(number(n, addresses) for n in field(arm, "value").named_children)
    require(banks == {"Self::F407": (0x40023840, 0x40023820, 0xe0042008),
                      "Self::G474": (0x40021058, 0x40021038, 0xe0042008),
                      "Self::H743|Self::H7primary": (0x580244e8, 0x58024490, 0x5c00103c),
                      "Self::C0|Self::G0": (0x4002103c, 0x4002102c, 0x40015808),
                      "Self::U0": (0x40021058, 0x40021038, 0x40015808),
                      "Self::F3": (0x4002101c, 0x40021010, 0xe0042008),
                      "Self::L1": (0x40023824, 0x40023818, 0xe0042008),
                      "Self::L4": (0x40021058, 0x40021038, 0xe0042008),
                      "Self::H7ab|Self::H7rs": (0x58024548, 0x58024490, 0x5c00103c),
                      "Self::H503|Self::H5": (0x44020c9c, 0x44020c74, 0x44024008),
                      "Self::L5": (0x40021058, 0x40021038, 0xe0044008),
                      "Self::U5|Self::Wba|Self::Wba50": (0x46020c9c, 0x46020c74, 0xe0044008),
                      "Self::U3": (0x40030c9c, 0x40030c74, 0xe0044008),
                      "Self::Wle|Self::Wb|Self::Wlprimary": (0x58000058, 0x58000038, 0xe004203c)},
            "budget timer clock/reset bank drift")
    for helper, expression in [
        ("primary_cpu", "(io.read(0xe000_ed00)>>4)&0xfff==part"),
        ("h7_primary", "primary_cpu(io,0xc27)&&io.read(0x5200_201c)&(3<<22)==1<<23"
                       "&&io.read(h743::RCC+0xa0)&8==0"),
        ("wl_primary", "primary_cpu(io,0xc24)&&io.read(0x5800_4020)&(1<<8)==0"
                       "&&io.read(0x5800_040c)&(1<<15)==0&&io.read(0x5800_0414)&1==0"),
    ]:
        body = text(field(item(timer, helper), "body"))
        code = "".join(line.split("//", 1)[0] for line in body.splitlines())
        require("".join(code.split()) == "{" + expression + "}", helper + " boot condition drift")
    check = compact(item(timer, "check"))
    require("Self::Wlprimary=>wl_primary(io)&&msi4(" in check and
            "(self!=Self::H7primary||h7_primary(io))&&" in check and
            "ifmatches!(self,Self::H7primary|Self::Wlprimary)||" in compact(item(timer,"init_configured")),
            "primary-only port must verify CPU2 state before timer setup")
    require_sequence(item(cfg, "periods_due"), ["ss_stm32::clock::matches(&mutio::Io,&CLOCK_CHECKS)",
                    "CLOCK.check(&mutio::Io)", "self.quota.wall.due(stamp(),BUDGET_COUNTS)"])
    require_sequence(item(cfg, "init"), ["CLOCK.init_configured(&mutio::Io,&CLOCK_CHECKS)", "CLOCK.init(&mutio::Io)"])
    require("Meter::new(BUDGET_COUNTS)" in compact(cfg), "billing must use timer counts")
    require_sequence(item(cfg, "ss_arch_budget"), ["rt.end_interval(End::Compare)", "schedule()"])


def init(timer, values):
    require_sequence(item(timer, "init"), ["self.check(io)", "self.start_counter(io)"])
    require_sequence(item(timer, "init_configured"), ["super::clock::matches(io,checks)", "self.start_counter(io)"])
    fn = item(timer, "start_counter")
    calls = list(walk(fn, "call_expression"))
    require_sequence(fn, ["io.update(enable,0,GATE)", "io.update(reset,0,GATE)",
                          "io.update(reset,GATE,0)", "io.write(BASE+0x2c,u32::MAX)",
                          "io.read(BASE+0x2c)", "io.write(BASE+0x14,1)", "disarm(io)", "io.write_byte(IPR,0x60)", "io.write(ISER,IRQ)"])
    require("ifio.read(BASE+0x2c)!=u32::MAX{returnErr(SsResult::State);}" in compact(fn),
            "a truncated timer must fail before start")
    require('#[cfg(ss_budget_irq="15")]io.update(IPR&!3,0xff00_0000,0x4000_0000);' in compact(fn)
            and '#[cfg(not(ss_budget_irq="15"))]io.write_byte(IPR,0x60);' in compact(fn)
            and 'letpriority_ok=io.read(IPR&!3)>>24==0x40;' in compact(fn)
            and 'ifpriority_ok&&io.read(ISER)&IRQ!=0' in compact(fn),
            "word-only NVIC priority and readback")
    writes = []
    for call in calls:
        if compact(field(call, "function")) in ("io.write", "io.write_byte"):
            writes.append(tuple(number(n, values) for n in field(call, "arguments").named_children))
    base = values["BASE"]
    expected = [(base + offset, value) for offset, value in [
        (0, 0), (0x0c, 0), (0x20, 0), (0x18, 0), (0x28, 0), (0x2c, 0xffffffff),
        (0x14, 1), (0x34, 32), (0x10, 0), (0, 1)]]
    expected += [(values["IPR"], 0x60), (values["ISER"], values["IRQ"])]
    require(writes == expected, "TIM5 output, prescaler, width, interrupt priority or enable drift")
    compare = single(walk(fn, "for_expression"), "TIM5 self-test")
    require(compact(field(compare, "value")) == "0..256", "TIM5 self-test bound")


def edge(timer):
    require_sequence(item(timer, "now"), ["io.read(CNT)"])
    disarm = item(timer, "disarm")
    require_sequence(disarm, ["io.write(DIER,0)", "io.write(SR,0)", "io.fence()",
                              "io.write(ICPR,IRQ)", "io.fence()"])
    arm = item(timer, "arm")
    writes = [compact(n) for n in walk(arm, "call_expression")
              if compact(field(n, "function")) in ("io.write", "io.write_byte", "io.update")]
    require(writes == ["io.write(CCR1,start.wrapping_add(grant))", "io.write(SR,0)",
                       "io.write(DIER,CC1)", "io.write(ISPR,IRQ)"], "TIM5 arm sequence or DMA request")
    require_sequence(arm, ["now(io)", *writes[:3], "io.fence()", "now(io)", writes[3], "io.fence()"])
    branch = single(walk(arm, "if_expression"), "TIM5 missed-compare branch")
    require(compact(field(branch, "condition")) == "now(io).wrapping_sub(start)>=grant",
            "a deadline exactly at arming must pend even at wrap")
    require_sequence(field(branch, "consequence"), [writes[3], "io.fence()"])


def check(tree):
    timer = tree("platform/stm32/src/budget.rs")
    for line in (15, 27, 28, 41, 45, 46, 50, 54):
        init(timer, constants(timer, line))
    edge(timer)
    clocks(tree, timer)
    rt = tree("arch/arm/runtime.rs")
    require_sequence(item(rt, "ss_arch_init"), ["write(0xe000_ed1c,0x4000_0000)",
                                               "write(0xe000_ed20,0x80ff_0000)", "quota::init()"])
    require_sequence(item(rt, "ss_arch_switch"), ["rt.end_interval(quota::End::Switch)", "rt.choose()"])
    require_sequence(item(rt, "ss_arch_tick"), ["rt.end_interval(quota::End::Tick)", "rt.periods_due()"])
    require('#[cfg(all(ss_v6m,ss_mpu))]write(0xe000_ed1c,0);' in compact(item(rt, "ss_arch_init")),
            "Armv6-M SVC priority with MPU")
    return {"irq": 50, "priority_m0plus": {"svc": 0, "budget": 64, "systick": 128, "pendsv": 192}, "alternate_g4_irq":28, "reviewed_irqs":[15,27,28,41,45,46,50,54], "channel": 1, "counter_bits": 32,
            "priority_bytes": {"svc": 64, "budget": 96, "systick": 128, "pendsv": 255}}
