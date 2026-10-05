#pragma once
#include "roro_config.h"

// Combines the primary and the aux limit switch of one roof half and one direction.
//
// A switch that is not mapped (selection "none") does not take part: with only one switch mapped
// that switch decides, whatever the logic says. Otherwise the logic (LimitLogic) applies:
//   LIMIT_PRIMARY  only the primary switch counts
//   LIMIT_AUX      only the aux switch counts
//   LIMIT_OR       either switch reports the limit
//   LIMIT_AND      both switches have to report the limit
inline bool roro_limit(int logic, bool primary_mapped, bool aux_mapped, bool primary, bool aux) {
  if (!aux_mapped)
    return primary;
  if (!primary_mapped)
    return aux;
  if (logic == LIMIT_AUX)
    return aux;
  if (logic == LIMIT_OR)
    return primary || aux;
  if (logic == LIMIT_AND)
    return primary && aux;
  return primary;
}
