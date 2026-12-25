/* Inserted into the existing Protected card client for this experiment only.
 * Consume the previous frame's reply before issuing another transfer. */
static RelayResult Origin_Exchange(volatile RelayReport *report, uint32_t round)
{
    report->magic = RELAY_BEGIN;
    SsBudget budget;
    if (ss_kernel_thread_budget(&budget) != SS_OK) { return RELAY_JOB; }
    report->missed = budget.missed_deadlines;
    if (report->missed || budget.app_exhaustions || budget.thread_exhaustions) { return RELAY_LATE; }
    if (round > 1u && round <= RELAY_ROUNDS + 1u)
    {
        uint32_t word = 0u;
        const uint32_t previous = round - 1u;
        if (ss_driver_can_receive_try(SS_DEVICE_CAN1, RELAY_REPLY_ID, &word) != SS_OK)
        {
            return RELAY_CAN_READ;
        }
        if (word != Relay_Frame(previous, Relay_Echo(Relay_Encode(previous)))) { return RELAY_REPLY; }
        Relay_Accept(report, previous);
    }
    if (round <= RELAY_ROUNDS)
    {
        const uint32_t data = Relay_Frame(round, Relay_Encode(round));
        if (ss_driver_can_send(SS_DEVICE_CAN1, RELAY_REQUEST_ID, data) != SS_OK) { return RELAY_CAN_SEND; }
        ++report->sent;
    }
    return RELAY_OK;
}
