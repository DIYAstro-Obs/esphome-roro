#pragma once
#include <string>

// Combines the primary and the aux limit switch of one roof half and one direction.
//
// A switch that is not mapped (selection "none") does not take part: with only one switch mapped
// that switch decides, whatever the logic says. Otherwise the logic applies:
//   primary  only the primary switch counts
//   aux      only the aux switch counts
//   or       either switch reports the limit
//   and      both switches have to report the limit
inline bool roro_limit(const std::string &logic, bool primary_mapped, bool aux_mapped, bool primary, bool aux) {
  if (!aux_mapped)
    return primary;
  if (!primary_mapped)
    return aux;
  if (logic == "aux")
    return aux;
  if (logic == "or")
    return primary || aux;
  if (logic == "and")
    return primary && aux;
  return primary;
}
