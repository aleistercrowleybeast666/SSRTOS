/* Freestanding RAM-only SD reference. No RTOS or vendor library.
 * Only the report is exported. No raw card bytes or unique identifiers. */
#include <stdint.h>
#include <stddef.h>
#define REG(a) (*(volatile uint32_t *)(uintptr_t)(a))
#if BENCH_H7
#define RCC 0x58024400u
#define GPIO 0x58020000u
#define HOST 0x52007000u
#define MHZ 64u
#else
#define RCC 0x40023800u
#define GPIO 0x40020000u
#define HOST 0x40012c00u
#define MHZ 16u
#endif
#define BIT(n) (1u << (n))
#define SD(o) REG(HOST + (o))
#define STA SD(0x34u)
#define RESP SD(0x14u)
#define CYCLES REG(0xe0001004u)
#define TEST_LBA 128u
typedef enum
{
    SD_OK = 0, SD_CLOCK, SD_TIMER, SD_NOREPLY, SD_CRC, SD_PROTOCOL, SD_NOTREADY,
    SD_DATAPATH, SD_LENGTH, SD_CHANGED, SD_WRITE_CHECK, SD_RESTORE_CHECK, SD_WRITE_LOCK
} SdCheckResult;
typedef struct
{
    uint32_t magic, status, phase, command, flags, completed, fnv, first, last;
    uint32_t ticks, card_switch, pass_mask, sequential, tested, restored, commit;
} FixtureReport;
static volatile FixtureReport s_card;
static uint32_t s_rca;
static uint32_t s_page[128];
static uint32_t s_original[128];

static void Timer_Wait(uint32_t us)
{
    const uint32_t start = CYCLES;
    for (uint32_t limit = 0u; limit < 2000000u && CYCLES-start < us*MHZ; ++limit) {}
}

static void Pin_Select(uint32_t port, uint32_t pin)
{
    const uint32_t shift = 2u*pin;
    const uint32_t af = port + 32u + (pin/8u)*4u;
    const uint32_t pos = 4u*(pin%8u);
    REG(af) = (REG(af) & ~(15u << pos)) | (12u << pos);
    REG(port+8u) |= 3u << shift;
    REG(port+12u) = (REG(port+12u) & ~(3u << shift)) | ((pin == 12u ? 0u : 1u) << shift);
    REG(port) = (REG(port) & ~(3u << shift)) | (2u << shift);
}

static SdCheckResult Host_Begin(void)
{
    REG(0xe000edfc) |= BIT(24);
#if BENCH_H7
    REG(0xe0001fb0) = 0xc5acce55u;
#endif
    REG(0xe0001000) |= 1u;
    uint32_t now = CYCLES;
    Timer_Wait(20u);
    if (now == CYCLES) { return SD_TIMER; }
    if ((REG(RCC) & BIT(24)) != 0u) { return SD_CLOCK; }
#if BENCH_H7
    REG(RCC+0xe0u) |= 12u;
    REG(RCC+0x28u) = (REG(RCC+0x28u) & ~0x3f3u) | 160u;
    REG(RCC+0x2cu) = (REG(RCC+0x2cu) & ~0x7000fu) | BIT(17) | 8u;
    REG(RCC+0x30u) = 49u | BIT(9) | (9u << 16) | BIT(24);
    REG(RCC+0x4cu) &= ~BIT(16);
    REG(RCC+0xd4u) |= BIT(16);
#else
    REG(RCC+0x30u) |= 12u;
    REG(RCC+0x44u) |= BIT(11);
    REG(RCC+4u) = (7u << 24) | (336u << 6) | 16u;
#endif
    REG(RCC) |= BIT(24);
    Timer_Wait(2000u);
    if ((REG(RCC) & BIT(25)) == 0u) { return SD_CLOCK; }
    Pin_Select(GPIO+0x800u, 8u);
    Pin_Select(GPIO+0x800u, 12u);
    Pin_Select(GPIO+0xc00u, 2u);
    SD(0u) = 0u;
    SD(4u) = BENCH_H7 ? 80u : 238u | BIT(8);
    SD(0u) = 3u;
    Timer_Wait(16000u);
    s_card.card_switch = (REG(GPIO+0x810u) >> 7) & 1u;
    return SD_OK;
}

static SdCheckResult Host_Command(uint32_t cmd, uint32_t arg)
{
    s_card.command = cmd;
    s_card.flags = 0u;
    SD(0x38u) = BENCH_H7 ? 0xfffu : 0x7ffu;
    SD(8u) = arg;
    const uint32_t response = cmd == 0u ? 0u : cmd == 2u ? 3u : (cmd == 41u && BENCH_H7) ? 2u : 1u;
    uint32_t control = BENCH_H7 ? BIT(12) | (response << 8) : BIT(10) | (response << 6);
    if (BENCH_H7 && (cmd == 17u || cmd == 24u)) { control |= BIT(6); }
    SD(12u) = cmd | control;
    const uint32_t start = CYCLES;
    do
    {
        const uint32_t flags = STA;
        if ((flags & 4u) != 0u) { s_card.flags = flags; return SD_NOREPLY; }
        if ((flags & 1u) != 0u && cmd != 41u) { s_card.flags = flags; return SD_CRC; }
        if ((flags & (cmd == 0u ? 128u : cmd == 41u ? 65u : 64u)) != 0u)
        {
            if (cmd == 0u || cmd == 2u || cmd == 41u) { return SD_OK; }
            if ((SD(16u) & 63u) != cmd) { return SD_PROTOCOL; }
            if (cmd != 3u && cmd != 8u && (RESP & 0xffffe008u) != 0u) { return SD_PROTOCOL; }
            return SD_OK;
        }
    } while (CYCLES-start < 50000u*MHZ);
    s_card.flags = STA;
    return SD_NOREPLY;
}

static SdCheckResult Host_Ready(void)
{
    const uint32_t started = CYCLES;
    do
    {
        Timer_Wait(500u);
        if (!BENCH_H7 || (STA & BIT(20)) == 0u)
        {
            const SdCheckResult result = Host_Command(13u, s_rca);
            if (result != SD_OK) { return result; }
            if ((RESP & 0x1f00u) == 0x900u) { return SD_OK; }
        }
    } while (CYCLES-started < 1000000u*MHZ);
    return SD_NOTREADY;
}

static SdCheckResult Card_Identify(void)
{
    SdCheckResult status = Host_Command(0u, 0u);
    Timer_Wait(4000u);
    if (status == SD_OK) { status = Host_Command(8u, 0x1aau); }
    if (status != SD_OK) { return status; }
    if ((RESP & 0xfffu) != 0x1aau) { return SD_PROTOCOL; }
    const uint32_t started = CYCLES;
    do
    {
        Timer_Wait(2500u);
        status = Host_Command(55u, 0u);
        if (status != SD_OK) { return status; }
        Timer_Wait(500u);
        status = Host_Command(41u, 0x40ff8000u);
        if (status != SD_OK) { return status; }
    } while ((RESP & BIT(31)) == 0u && CYCLES-started < 1600000u*MHZ);
    if ((RESP >> 30) != 3u) { return SD_NOTREADY; }
    Timer_Wait(2000u);
    status = Host_Command(2u, 0u);
    if (status != SD_OK) { return status; }
    Timer_Wait(1000u);
    status = Host_Command(3u, 0u);
    if (status != SD_OK) { return status; }
    s_rca = RESP & 0xffff0000u;
    if (s_rca == 0u) { return SD_PROTOCOL; }
    Timer_Wait(1000u);
    return Host_Command(7u, s_rca);
}

static SdCheckResult Card_Read(uint32_t lba, uint32_t *out)
{
    if (lba > 3u && lba != TEST_LBA) { return SD_PROTOCOL; }
    SdCheckResult r = Host_Ready();
    if (r != SD_OK) { return r; }
    Timer_Wait(500u);
    SD(0x2cu) = 0u;
    SD(0x24u) = 60000u;
    SD(0x28u) = 512u;
    SD(0x2cu) = BENCH_H7 ? 0x92u : 0x93u;
    r = Host_Command(17u, lba);
    if (r != SD_OK) { return r; }
    uint32_t count = 0u;
    const uint32_t start = CYCLES;
    do
    {
        const uint32_t f = STA;
        if ((f & (BENCH_H7 ? 0xa3au : 0x23au)) != 0u) { s_card.flags = f; return SD_DATAPATH; }
        if ((f & (BENCH_H7 ? BIT(15) : BIT(21))) != 0u)
        {
            if (count >= 128u) { s_card.flags = f; return SD_LENGTH; }
            for (unsigned n = 0; n < (BENCH_H7 ? 8u : 1u); ++n) { out[count++] = SD(0x80u); }
        }
        else if ((f & BIT(8)) != 0u && !(f & (BENCH_H7 ? BIT(12) : BIT(13))))
        {
            s_card.flags = f;
            SD(0x2cu) = 0u;
            if (count != 128u || SD(0x30u) != 0u || (!BENCH_H7 && (f & BIT(10)) == 0u))
            {
                s_card.flags = f;
                return SD_LENGTH;
            }
            return SD_OK;
        }
    } while (CYCLES-start < 500000u*MHZ);
    s_card.flags = STA;
    return SD_DATAPATH;
}

static uint32_t Card_Digest(const uint32_t *words)
{
    const uint8_t *p = (const uint8_t *)words;
    uint32_t hash = 2166136261u;
    for (unsigned i = 0u; i < 512u; ++i) { hash = (hash ^ p[i])*16777619u; }
    return hash;
}


#if WRITE_RESTORE
static uint32_t s_pattern[128];
static SdCheckResult Card_Program(const uint32_t *in)
{
    SdCheckResult r = Host_Ready();
    if (r != SD_OK) { return r; }
    Timer_Wait(1000u);
    SD(0x2cu) = 0u;
    SD(0x24u) = 100000u;
    SD(0x28u) = 512u;
    if (BENCH_H7) { SD(0x2cu) = 0x90u; }
    r = Host_Command(24u, TEST_LBA);
    if (r != SD_OK) { return r; }
    if (!BENCH_H7) { SD(0x2cu) = 0x91u; }
    uint32_t count = 0u;
    const uint32_t start = CYCLES;
    do
    {
        const uint32_t f = STA;
        if ((f & (BENCH_H7 ? 0xa3au : 0x23au)) != 0u) { s_card.flags = f; return SD_DATAPATH; }
        if ((f & BIT(8)) != 0u && (f & BIT(12)) == 0u)
        {
            s_card.flags = f;
            SD(0x2cu) = 0u;
            if (count != 128u || SD(0x30u) != 0u || (!BENCH_H7 && !(f & BIT(10))))
            {
                return SD_LENGTH;
            }
            Timer_Wait(3000u);
            return Host_Ready();
        }
        if (count < 128u && (f & BIT(14)) != 0u)
        {
            for (unsigned n = 0u; n < 8u; ++n) { SD(0x80u) = in[count++]; }
        }
    } while (CYCLES-start < 600000u*MHZ);
    s_card.flags = STA;
    return SD_DATAPATH;
}

static SdCheckResult Card_TestRestore(void)
{
    s_card.phase = 6u;
    for (unsigned i = 0; i < 128u; ++i) { s_pattern[i] = 0x53441122u ^ (i*0x9e3779b9u); }
    if (Card_Digest(s_original) == Card_Digest(s_pattern)) { return SD_WRITE_LOCK; }
    s_card.pass_mask |= 8u;
    SdCheckResult test = Card_Program(s_pattern);
    if (test != SD_OK) { return test; }
    s_card.phase = 7u;
    test = Card_Read(TEST_LBA, s_page);
    if (test != SD_OK) { return test; }
    for (unsigned i = 0u; i < 128u; ++i)
    {
        if (s_page[i] != s_pattern[i]) { test = SD_WRITE_CHECK; }
    }
    if (test == SD_OK) { s_card.tested = 1u; }
    s_card.phase = 8u;
    SdCheckResult restore = Card_Program(s_original);
    if (restore != SD_OK) { return restore; }
    s_card.phase = 9u;
    restore = Card_Read(TEST_LBA, s_page);
    if (restore != SD_OK) { return restore; }
    for (unsigned i = 0u; i < 128u; ++i)
    {
        if (s_original[i] != s_page[i]) { return SD_RESTORE_CHECK; }
    }
    s_card.restored = 1u;
    return test;
}
#endif

static SdCheckResult Card_Exercise(void)
{
    s_card.phase = 1u;
    SdCheckResult r = Host_Begin();
    if (r != SD_OK) { return r; }
    s_card.phase = 2u;
    r = Card_Identify();
    if (r != SD_OK) { return r; }
    s_card.phase = 3u;
    for (unsigned i = 0u; i < 8u; ++i)
    {
        r = Card_Read(0u, s_page);
        if (r != SD_OK) { return r; }
        const uint32_t digest = Card_Digest(s_page);
        if (i == 0u) { s_card.first = digest; }
        if (s_card.first != digest) { return SD_CHANGED; }
        s_card.last = digest;
        s_card.completed++;
    }
    s_card.pass_mask = 1u;
    s_card.phase = 4u;
    uint32_t rolling = 2166136261u;
    for (unsigned i = 0u; i < 4u; ++i)
    {
        r = Card_Read(i, s_page);
        if (r != SD_OK) { return r; }
        rolling = (rolling ^ Card_Digest(s_page))*16777619u;
        ++s_card.sequential;
    }
    s_card.fnv = rolling;
    s_card.pass_mask |= 2u;
    s_card.phase = 5u;
    r = Card_Read(TEST_LBA, s_original);
    if (r == SD_OK) { r = Card_Read(TEST_LBA, s_page); }
    if (r != SD_OK) { return r; }
    for (unsigned i = 0u; i < 128u; ++i)
    {
        if (s_original[i] != s_page[i]) { return SD_CHANGED; }
    }
    s_card.pass_mask |= 4u;
#if WRITE_RESTORE
    return Card_TestRestore();
#else
    return SD_OK;
#endif
}

void Fixture_Run(void)
{
    for (unsigned i = 0u; i < sizeof(s_card)/4u; ++i) { ((volatile uint32_t *)&s_card)[i] = 0u; }
    s_card.magic = 0x53445231u;
    s_card.status = Card_Exercise();
    s_card.ticks = CYCLES;
    if (s_card.status == SD_OK)
    {
        for (unsigned i = 0u; i < 128u; ++i)
        {
            ((volatile uint32_t *)s_page)[i] = 0u;
            ((volatile uint32_t *)s_original)[i] = 0u;
        }
    }
    __asm__ volatile("dmb" ::: "memory");
    s_card.commit = 0x43544d54u;
    for (;;) { __asm__ volatile("nop"); }
}
__attribute__((naked,section(".entry"))) void Reset_Handler(void)
{
    __asm__ volatile("ldr sp, =_top\nb Fixture_Run");
}
