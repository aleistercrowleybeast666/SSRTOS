/* F4-C only. Single trusted Standard peer on PB10 / PB11, HSI 16 MHz.
 * No other port or device is initialized. This is not a Protected BSP. */
#define PEER_REG(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define PEER_SR PEER_REG(0x40004800u)
#define PEER_DR PEER_REG(0x40004804u)

static void Peer_Init(void)
{
    PEER_REG(0x40023830u) |= 1u << 1;
    PEER_REG(0x40023840u) |= 1u << 18;
    (void)PEER_REG(0x40023840u);
    PEER_REG(0x40020424u) = (PEER_REG(0x40020424u) & ~0xff00u) | 0x7700u;
    PEER_REG(0x4002040cu) = (PEER_REG(0x4002040cu) & ~0xf00000u) | 0x500000u;
    PEER_REG(0x40020400u) = (PEER_REG(0x40020400u) & ~0xf00000u) | 0xa00000u;
    PEER_REG(0x40004808u) = 139u;
    PEER_REG(0x4000480cu) = 0x200cu;
    (void)PEER_SR;
    (void)PEER_DR;
}

static SsResult Peer_Send(uint8_t value)
{
    if ((PEER_SR & 0x80u) == 0u) { return SS_WOULD_BLOCK; }
    PEER_DR = value;
    return SS_OK;
}

static SsResult Peer_Receive(uint32_t *value)
{
    const uint32_t sr = PEER_SR;
    if ((sr & 15u) != 0u)
    {
        (void)PEER_DR;
        return SS_IO;
    }
    if ((sr & 0x20u) == 0u) { return SS_WOULD_BLOCK; }
    *value = PEER_DR & 255u;
    return SS_OK;
}
