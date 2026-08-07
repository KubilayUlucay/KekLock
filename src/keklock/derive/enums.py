"""Semantics for the match_paths state columns.

Valve does not document these. Everything here was derived empirically from
match 98047070 (12 players, 2548 s, 86 deaths) by correlating the columns
against events whose ground truth we already know. The evidence is recorded
alongside each mapping so it can be challenged or re-derived later.

Re-derive with: scripts/explore_enums.py and scripts/explore_speed.py
"""

from __future__ import annotations

from enum import IntEnum

# --- health ---------------------------------------------------------------
# Confirmed: 0-100, a percentage of max health, not an absolute value.
#   - min 0, max 100, median 84 across 30,580 samples
#   - health == 0 occurred 3,510 player-seconds; 86 deaths x mean
#     death_duration_s = 3,814 expected. 92% agreement, the shortfall being
#     1 Hz sampling granularity.
# So: dead  <=>  health == 0.  Do NOT use move_type to detect death.
HEALTH_IS_PERCENT = True


class CombatType(IntEnum):
    """What kind of fight the player is in.

    Evidence: at the exact second of a kill, 73% of victims were in state 1
    and only 19% in state 0. State 1 also carries the lowest mean health
    (64 vs 69/82/82) and never co-occurs with being dead.
    """

    NONE = 0  # not fighting. 63% of samples. Includes all dead player-seconds.
    PLAYER = 1  # fighting a hero. 22% of samples. Lowest mean health.
    NPC = 2  # fighting NPCs while mobile. mean health 82.
    NPC_STATIONARY = 3  # farming. mean health 82, slowest median speed (142).


#: States that mean "this player is in a hero fight right now".
FIGHTING_HERO = frozenset({CombatType.PLAYER})

#: States that mean "this player is farming rather than fighting".
FARMING = frozenset({CombatType.NPC, CombatType.NPC_STATIONARY})


class MoveType(IntEnum):
    """How the player is moving.

    Ranked by median speed in world units/second, measured over consecutive
    1 Hz samples. Only GROUND and ZIPLINE are high confidence; the middle of
    the range is not yet separable by speed alone and the names below are
    provisional. Do not present the provisional ones to the user as fact.
    """

    GROUND = 0  # median 192 u/s, 68% of samples, and the only state that
    #             ever coincides with health == 0. Default locomotion.
    PROVISIONAL_1 = 1  # median 305 u/s
    PROVISIONAL_2 = 2  # median 433 u/s, only 8 samples
    PROVISIONAL_3 = 3  # median 344 u/s
    PROVISIONAL_4 = 4  # median 485 u/s
    PROVISIONAL_5 = 5  # median 168 u/s, only 46 samples, slowest state
    ZIPLINE = 6  # median 857 u/s, p90 1323. 2.5-4x every other state and
    #              9% of samples with mean health 87. Confidently the zipline.
    PROVISIONAL_7 = 7  # median 372 u/s, 11% of samples
    PROVISIONAL_8 = 8  # median 387 u/s


#: Movement states we are confident about. Anything else stays numeric.
CONFIDENT_MOVE_TYPES = frozenset({MoveType.GROUND, MoveType.ZIPLINE})

# --- timing ---------------------------------------------------------------
# death_details.game_time_s aligns with the timeline t_s index, but the
# health==0 sample appears one second later: 3.5% of victims read as dead at
# t+0 versus 52% at t+1 and 72% at t+5. Treat the death timestamp as the
# killing blow and expect the dead state from t+1.
DEATH_STATE_LAG_S = 1

# --- geometry -------------------------------------------------------------
# Dequantised coordinates span roughly x [-9286, 9184], y [-10221, 10409]
# in match 98047070, i.e. about 20k world units across. Use /v1/assets/map
# objective_positions to anchor these to named map locations.
