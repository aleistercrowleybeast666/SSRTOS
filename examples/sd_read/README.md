# Read sector zero

`ss new BoardRead sd_read` creates a Standard F407VE project. Run `ss build BoardRead` and `ss verify BoardRead`. No software simulation of the card is claimed. `ss test BoardRead` is refused with SS512.

Only use this image on a board wired for a 3.3 V SDHC/SDXC card with external pull-ups, PC8/D0, PC12/CK and PD2/CMD. Do not use it on a board routing those pins to other equipment. The example cannot issue a write or request a sector beyond LBA 0. The card must already be powered at startup. Power down before changing cards.

A single thread polls once per tick until the request completes. Its 512-byte destination is on the stack. Observe `s_status`, `s_reads` and `s_has_signature` in a debugger. The last value only reports a 55 AA trailer. It does not verify partitions or mount a filesystem. See [protocol and limits](../../docs/SD_READ.md).
