#pragma once

// The state of the roof as one explicit value. The "Observatory Status" text sensor is only a view of
// it (set_roof_state publishes roro_state_text()); logic compares RS_* constants, never texts.
//
//   RS_UNKNOWN       nothing known yet (after boot, before the first limit evaluation)
//   RS_CLOSED/OPEN   the roof stands on its limit switch(es), or a sequence ended successfully
//   RS_INTERMEDIATE  the roof is on no limit switch (stopped halfway, moved by hand, unknown without limits)
//   RS_PRECHECK .. RS_CLOSING   a sequence is running (checks, warning phase, travel)
//   RS_STOPPED       transient after a stop or an error; becomes INTERMEDIATE / OPEN / CLOSED
enum RoofState : int {
  RS_UNKNOWN = 0,
  RS_CLOSED,
  RS_OPEN,
  RS_INTERMEDIATE,
  RS_PRECHECK,
  RS_WARNING,
  RS_OPENING,
  RS_CLOSING,
  RS_STOPPED,
};

// Text of the status sensor (unchanged since the status was a string; tests and automations use it).
inline const char *roro_state_text(int state) {
  switch (state) {
    case RS_CLOSED:
      return "CLOSED";
    case RS_OPEN:
      return "OPEN";
    case RS_INTERMEDIATE:
      return "INTERMEDIATE";
    case RS_PRECHECK:
      return "Pre-Check...";
    case RS_WARNING:
      return "Warning...";
    case RS_OPENING:
      return "Opening...";
    case RS_CLOSING:
      return "Closing...";
    case RS_STOPPED:
      return "STOPPED";
    default:
      return "";
  }
}

// A movement in the log (dir: 1 open, -1 close).
inline const char *roro_move_text(int dir) { return dir > 0 ? "Opening" : "Closing"; }

// A sequence is active (checks, warning phase or travel).
inline bool roro_state_is_sequence(int state) {
  return state == RS_PRECHECK || state == RS_WARNING || state == RS_OPENING || state == RS_CLOSING;
}
