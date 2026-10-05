#pragma once

// Compile-time configuration of the roof. The RORO_* macros are build flags generated from
// esphome-roro/config/roro-config.yaml by esphome-roro/core/boot.yaml.
#if !defined(RORO_ROOF_MODE) || !defined(RORO_DRIVE_IMPULSE) || !defined(RORO_LIMIT_LOGIC_OPEN) || \
    !defined(RORO_LIMIT_LOGIC_CLOSE)
#error "roro-config: build flags are missing, check esphome-roro/config/roro-config.yaml and core/boot.yaml"
#endif

enum RoofMode : int { ROOF_SINGLE = 0, ROOF_DUAL_SYNC = 1, ROOF_DUAL_STAGGER = 2 };
enum LimitLogic : int { LIMIT_PRIMARY = 0, LIMIT_AUX = 1, LIMIT_OR = 2, LIMIT_AND = 3 };

constexpr int roro_roof_mode = RORO_ROOF_MODE;
constexpr bool roro_single = (roro_roof_mode == ROOF_SINGLE);          // one roof half
constexpr bool roro_stagger = (roro_roof_mode == ROOF_DUAL_STAGGER);   // second half starts later
constexpr bool roro_impulse = (RORO_DRIVE_IMPULSE != 0);               // impulse drive instead of motor relays
constexpr int roro_limit_logic_open = RORO_LIMIT_LOGIC_OPEN;
constexpr int roro_limit_logic_close = RORO_LIMIT_LOGIC_CLOSE;
