#pragma once
#include <string>
#include "roro_config.h"

// Combines the primary and the aux limit switch of one roof half and one direction.
//
// A switch that is not wired does not take part: with only one switch wired that switch decides,
// whatever the logic says. Otherwise the logic (LimitLogic) applies:
//   LIMIT_PRIMARY  only the primary switch counts
//   LIMIT_AUX      only the aux switch counts
//   LIMIT_OR       either switch reports the limit
//   LIMIT_AND      both switches have to report the limit
inline bool roro_limit(int logic, bool primary_wired, bool aux_wired, bool primary, bool aux) {
  if (!aux_wired)
    return primary;
  if (!primary_wired)
    return aux;
  if (logic == LIMIT_AUX)
    return aux;
  if (logic == LIMIT_OR)
    return primary || aux;
  if (logic == LIMIT_AND)
    return primary && aux;
  return primary;
}

// The roof half stands on its limit: pass the states of its primary and aux switch (the logical limit
// sensors, which are always up to date; an unwired switch is a stand-in that stays false).
inline bool roro_limit_open_h1(bool primary, bool aux) {
  return roro_limit(roro_limit_logic_open, roro_has_limit_open_h1, roro_has_limit_open_aux_h1, primary, aux);
}
inline bool roro_limit_close_h1(bool primary, bool aux) {
  return roro_limit(roro_limit_logic_close, roro_has_limit_close_h1, roro_has_limit_close_aux_h1, primary, aux);
}
inline bool roro_limit_open_h2(bool primary, bool aux) {
  return roro_limit(roro_limit_logic_open, roro_has_limit_open_h2, roro_has_limit_open_aux_h2, primary, aux);
}
inline bool roro_limit_close_h2(bool primary, bool aux) {
  return roro_limit(roro_limit_logic_close, roro_has_limit_close_h2, roro_has_limit_close_aux_h2, primary, aux);
}

// The limit at which a manual motor switch (slots/motor.yaml) of one drive switches itself off.
// A half with one drive: the limit of the half (limit logic, as for the sequences). A half with two drives (aux
// relays): the drive's own switch, the primary one for the first drive and the aux one for the second, or the limit
// of the half when that switch is not wired. No switch wired for the direction: never (runs until switched off).
inline bool roro_manual_limit(bool open, int half, bool second, bool primary, bool aux) {
  const bool h1 = half == 1;
  if (h1 ? roro_has_aux_drive_h1 : roro_has_aux_drive_h2) {
    const bool own_wired = second ? (h1 ? (open ? roro_has_limit_open_aux_h1 : roro_has_limit_close_aux_h1)
                                         : (open ? roro_has_limit_open_aux_h2 : roro_has_limit_close_aux_h2))
                                  : (h1 ? (open ? roro_has_limit_open_h1 : roro_has_limit_close_h1)
                                        : (open ? roro_has_limit_open_h2 : roro_has_limit_close_h2));
    if (own_wired)
      return second ? aux : primary;
  }
  if (h1)
    return open ? roro_limit_open_h1(primary, aux) : roro_limit_close_h1(primary, aux);
  return open ? roro_limit_open_h2(primary, aux) : roro_limit_close_h2(primary, aux);
}

// The entity name of a limit switch, for the alarm texts ("Limit Close Aux", "Limit Open (Half 2)").
inline std::string roro_limit_name(bool open, bool aux, int half) {
  std::string n = open ? "Limit Open" : "Limit Close";
  if (aux)
    n += " Aux";
  if (!roro_single)
    n += half == 1 ? " (Half 1)" : " (Half 2)";
  return n;
}

// The alarm when an open and a close switch of one half (1 or 2) are on at the same time.
inline std::string roro_conflict_text(int half) {
  if (roro_single)
    return "ERROR: Limit Open and Close Active!";
  return half == 1 ? "ERROR: Limit Open and Close Active (Half 1)!" : "ERROR: Limit Open and Close Active (Half 2)!";
}
