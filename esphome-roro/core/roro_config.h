#pragma once

// Compile-time configuration of the roof. The RORO_* macros are build flags generated from
// esphome-roro/config/roro-config.yaml by esphome-roro/core/boot.yaml.
#if !defined(RORO_ROOF_MODE) || !defined(RORO_LIMIT_LOGIC_OPEN) || !defined(RORO_LIMIT_LOGIC_CLOSE) || \
    !defined(RORO_HAS_LIMIT_OPEN_H1) || !defined(RORO_HAS_POWER_H1) || !defined(RORO_POWER_SHARED) || \
    !defined(RORO_DRIVE_IMPULSE) || !defined(RORO_HAS_AUX_DRIVE_H1)
#error "roro-config: build flags are missing, check esphome-roro/config/roro-config.yaml and core/boot.yaml"
#endif

#include <cmath>
#include <cstdint>

enum RoofMode : int { ROOF_SINGLE = 0, ROOF_DUAL_SYNC = 1, ROOF_DUAL_STAGGER = 2 };
enum LimitLogic : int { LIMIT_PRIMARY = 0, LIMIT_AUX = 1, LIMIT_OR = 2, LIMIT_AND = 3 };

constexpr int roro_roof_mode = RORO_ROOF_MODE;
constexpr bool roro_single = (roro_roof_mode == ROOF_SINGLE);          // one roof half
constexpr bool roro_stagger = (roro_roof_mode == ROOF_DUAL_STAGGER);   // second half starts later
constexpr int roro_limit_logic_open = RORO_LIMIT_LOGIC_OPEN;
constexpr int roro_limit_logic_close = RORO_LIMIT_LOGIC_CLOSE;
// drive: impulse (the drive runs by itself after a pulse and may have its own remote) or relay (H-bridge)
constexpr bool roro_impulse = RORO_DRIVE_IMPULSE;

// Which limit switches are wired (1 = an input is assigned in roro-config.yaml, 0 = none).
// An unwired switch does not exist as an entity; its stand-in never reports the limit.
constexpr bool roro_has_limit_open_h1 = RORO_HAS_LIMIT_OPEN_H1;
constexpr bool roro_has_limit_open_aux_h1 = RORO_HAS_LIMIT_OPEN_AUX_H1;
constexpr bool roro_has_limit_close_h1 = RORO_HAS_LIMIT_CLOSE_H1;
constexpr bool roro_has_limit_close_aux_h1 = RORO_HAS_LIMIT_CLOSE_AUX_H1;
constexpr bool roro_has_limit_open_h2 = RORO_HAS_LIMIT_OPEN_H2;
constexpr bool roro_has_limit_open_aux_h2 = RORO_HAS_LIMIT_OPEN_AUX_H2;
constexpr bool roro_has_limit_close_h2 = RORO_HAS_LIMIT_CLOSE_H2;
constexpr bool roro_has_limit_close_aux_h2 = RORO_HAS_LIMIT_CLOSE_AUX_H2;

// A direction of one half is judged by at least one limit switch.
constexpr bool roro_has_open_h1 = roro_has_limit_open_h1 || roro_has_limit_open_aux_h1;
constexpr bool roro_has_close_h1 = roro_has_limit_close_h1 || roro_has_limit_close_aux_h1;
constexpr bool roro_has_open_h2 = roro_has_limit_open_h2 || roro_has_limit_open_aux_h2;
constexpr bool roro_has_close_h2 = roro_has_limit_close_h2 || roro_has_limit_close_aux_h2;

// No limit switch at all for a direction (all halves): the travel time decides.
constexpr bool roro_no_open_limits = roro_single ? !roro_has_open_h1 : (!roro_has_open_h1 && !roro_has_open_h2);
constexpr bool roro_no_close_limits = roro_single ? !roro_has_close_h1 : (!roro_has_close_h1 && !roro_has_close_h2);
constexpr bool roro_has_any_limit = !roro_no_open_limits || !roro_no_close_limits;

// Power relays of the drives (an unwired one needs no switch-on delay).
constexpr bool roro_has_power_h1 = RORO_HAS_POWER_H1;
constexpr bool roro_has_power_h2 = RORO_HAS_POWER_H2;
constexpr bool roro_has_power = roro_has_power_h1 || roro_has_power_h2;
// Both halves on the same power relay (relay_power_h2 = relay_power_h1, e.g. a main contactor).
constexpr bool roro_power_shared = RORO_POWER_SHARED;

// A second drive per half (relay_open_aux_hN / relay_close_aux_hN, e.g. one linear actuator per side).
constexpr bool roro_has_aux_drive_h1 = RORO_HAS_AUX_DRIVE_H1;
constexpr bool roro_has_aux_drive_h2 = RORO_HAS_AUX_DRIVE_H2;

// Seconds from a number entity to milliseconds for a delay (a value that is not set yet counts as 0).
inline uint32_t roro_ms(float seconds) {
  return (std::isnan(seconds) || seconds <= 0.0f) ? 0 : (uint32_t) (seconds * 1000.0f + 0.5f);
}

// Milliseconds of one minute of the values in minutes ("Unsafe Override Duration", "Reboot Without Home Assistant").
// Only the simulation shortens it with a build flag, so that a test does not wait minutes.
#ifndef RORO_MINUTE_MS
#define RORO_MINUTE_MS 60000
#endif
constexpr uint32_t roro_minute_ms = RORO_MINUTE_MS;

// Minutes of a number entity in milliseconds (a value that is not set yet counts as 0).
inline uint32_t roro_minutes_ms(float minutes) {
  return (std::isnan(minutes) || minutes <= 0.0f) ? 0 : (uint32_t) (minutes + 0.5f) * roro_minute_ms;
}

// The duration of the unsafe inputs override (minutes of a number entity) in milliseconds, at least one minute.
inline uint32_t roro_override_ms(float minutes) {
  const uint32_t whole = (std::isnan(minutes) || minutes < 1.0f) ? 1 : (uint32_t) (minutes + 0.5f);
  return whole * roro_minute_ms;
}

// Whole minutes until the override ends (rounded up: "1" until the last minute has passed).
inline float roro_override_left_min(uint32_t end_ms, uint32_t now_ms) {
  const int32_t left = (int32_t) (end_ms - now_ms);
  return left <= 0 ? 0.0f : (float) (((uint32_t) left + roro_minute_ms - 1) / roro_minute_ms);
}
