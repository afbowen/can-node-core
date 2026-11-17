#include "boot_state.h"

static bool usable(const struct boot_state *state, unsigned slot)
{
    return slot < 2 && (state->valid_mask & (1U << slot));
}

unsigned boot_choose(struct boot_state *state, const bool image_valid[2])
{
    for (unsigned i = 0; i < 2; ++i) {
        if (!image_valid[i]) { state->valid_mask &= ~(1U << i); }
    }
    if (!usable(state, state->confirmed)) { state->confirmed = FW_NO_SLOT; }
    if (!usable(state, state->previous)) { state->previous = FW_NO_SLOT; }

    if (state->phase == BOOT_TRIAL) {
        if (state->candidate < 2) { state->valid_mask &= ~(1U << state->candidate); }
        state->candidate = FW_NO_SLOT;
        state->phase = BOOT_IDLE;
    }
    if (state->phase == BOOT_VERIFIED && usable(state, state->candidate)) {
        state->phase = BOOT_TRIAL;
        state->boot_id++;
        return state->candidate;
    }
    state->candidate = FW_NO_SLOT;
    state->phase = BOOT_IDLE;

    if (!usable(state, state->confirmed) || state->attempts[state->confirmed] >= 3) {
        if (usable(state, state->previous) && state->attempts[state->previous] < 3) {
            state->confirmed = state->previous;
            state->previous = FW_NO_SLOT;
        } else {
            state->confirmed = FW_NO_SLOT;
        }
    }
    if (state->confirmed == FW_NO_SLOT) { return FW_NO_SLOT; }
    state->attempts[state->confirmed]++;
    state->boot_id++;
    return state->confirmed;
}
