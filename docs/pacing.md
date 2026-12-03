# Pacing

How a year of history is fitted into a few minutes. `web/clock.js` owns the
calculation. It is pure and deterministic: the same history always gives the
same schedule, and nothing is reordered.

## The clock

1. **Baseline.** Build an elastic baseline from recorded observations, session
   starts and ends, and resolved messages. Repeated observations in the same
   second count once. Quiet gaps are compressed logarithmically and empty
   intervals are bounded.
2. **Signals.** Count tokens, session starts and messages in 15-minute windows,
   or one-minute windows for histories under two hours. Compare each signal
   with its four preceding windows. Session-total checkpoints are left out of
   token rates, and token comparisons reset where coverage changes.
3. **Changes.** Select at most two strong, distinct changes per signal. Slow
   the lead-in gently, then let the burst play at normal speed.
4. **Easing.** Speed changes ease over about one second and stay between 0.75x
   and 2x the baseline. Speed changes by at most 0.5 per baseline second,
   looking ahead as well as back, so the replay slows before a protected
   moment.
5. **One clock.** The modifiers are integrated into one monotone clock with an
   inverse for seeking. The budget is roughly 165 seconds including reading
   pauses. The finished schedule is never rescaled to hit a duration, since
   that would undo the speed limits.

Long stretches between milestones can repeat the same picture. Once a stretch
passes eight baseline seconds, its middle speeds up: to 2x for timing-only
activity and 1.6x where usage or messages are recorded. Both ends keep their
pace and detected bursts stay protected.

## How long a history gets

Duration follows recorded detail, not session count alone.

- Each agent's activity is counted in minute buckets. A bucket with recorded
  usage or a message has weight 1; a timing-only bucket has weight 0.1.
  Repeated lines in a bucket add nothing, and gaps are never filled.
- The moving part of the replay gets one second per 500 weighted buckets.
- A floor keeps small histories watchable: 3 seconds plus 0.3 seconds per
  session, up to 14 seconds.
- Token size does not change the allowance. It only shapes the gentle speed
  changes above.

## Reading pauses

Pauses scale with detail, from the short value for a sparse history to the long
value once the activity allowance reaches 60 seconds.

| Moment | Pause |
| --- | --- |
| Opening, the first tool | 5 to 7 seconds |
| The second tool | 4 to 5 seconds |
| First message between agents | 6 to 7 seconds |
| First sub-agents | 5.5 to 6.5 seconds |
| Most sessions have usage records | 4.5 to 5.5 seconds |
| Ending | 4 to 6 seconds |

Later tools show their caption while playback continues. Distinct milestones
keep at least four seconds of animation between pauses; only crowded intervals
expand. Moments that are not in the history produce no pause. Manual pauses are
outside the runtime estimate, and hovering never pauses.

## Animation

- Activity pulses last 1.1 playback seconds with soft fades. Overlapping
  updates extend a pulse; they never restart its fade.
- Message flights last 3 seconds. The first message pauses halfway through its
  flight.
- Agents keep fixed positions for a viewport through playback, seeking and
  restart. Positions are recomputed only when the viewport changes.
- The calendar cursor updates every frame. Counters ease between recorded
  values and show exact totals when paused, on seeking and at the end.
- Captions and transitions run on playback time, so pausing freezes them and
  the video keeps them.

## Verification

`tests/clock.test.cjs` checks ordering, invertibility, bounded and smooth speed
changes, coverage handling and small histories. `tests/browser_check.py` checks
the milestones, exact paused and final totals, seeking and restart in a real
browser. The command-line video export writes a `.pacing.json` audit beside
each preview.
