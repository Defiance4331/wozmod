# Reading recipe: is a census candidate a frame-rate bug?

Every reader of the frame-tie census follows this file. `tools/frame_tie_read.py` builds the packets and merges the
verdicts into `data/frame_tie/verdicts.tsv`.

## Steps

1. Read your packet once.
2. Give every candidate a verdict from the table below, opening other functions only where a verdict needs one.
3. Write both output files once, at the end. You are done when every candidate the packet lists has a verdict, by its
   own row or its function's.

Keep the whole reading within about 90,000 tokens.

## What you are judging

wozmod runs Musou Orochi Z's update tick N times a second (up to 240) where the stock game runs it 60 times. The
stock code mostly assumes 60 updates a second. wozmod's true-rate catalogue (`data/true_rate/*.toml`) corrects the
places that step once a tick: it scales a constant (`operand`), replaces code (`patch`), or lets an instruction run
only on the ticks that complete a 60 Hz period (`gate`, with `when` = `tick60`, `once` per stock character update,
or `frame60` per 1/60 s of drawn frames).

An oracle ran the game at 60 and at 240 and counted, for each instruction that writes memory, in how many 60 Hz
periods it ran. A packet lists the instructions that ran more often at 240 ("per-tick" candidates; a ratio near 4
means it runs every tick). Running every tick is not itself wrong. You decide, by reading the code, whether what the
instruction writes is still right when it runs N/60 times as often.

### Candidates that never ran

Some packets list candidates no recorded battle ran ("none of which ran"): rare branches, rare modes, menus, error
paths. They have no counts, so the reading has to say how often the code would run if a player reached it. Find its
way in (the callers, the packet's line on the scenes that reach it, `disasm.py refs` for a function only a vtable or
a function pointer holds) and judge by how often that path runs: once a tick or a drawn frame, once per event, or
only outside the true rate.

The true rate is on only in the passes of scene 2 (the battle) and scene 6 (an event). Every other scene (title,
menus, camp, results, saving, the gallery) runs 60 updates a second; at most the first pass after a battle runs at
N, once. The pause screen is its own scene, 7: the main loop calls it (run_battle_mode 0x53FB60, at 0x4015FC) only
when the scene number 0x7C8518 is 7 (the test at 0x401545), so it runs at 60 too. What a battle draws or steps
itself (the HUD, its banners and popups, the minimap) runs in scene 2, at N. Call code `off-rate` only when its way
in is shown to stay outside scenes 2 and 6.

## The game's own time values (already right at any rate)

A value derived from one of these is scaled to real time, so a step multiplied by it is fine:

- the `dt` argument of the tick functions (1.0 at stock; 60/N at N), for example the character step 0x412280
  (character, dt, far-update factor, flag), the projectile step 0x42C230 (projectile, dt), the camera 0x429790
  (controller, dt, 60.0), the event step's dt (0x49CDF0), the effects clock 0x517CB0;
- the character step stored at chr+0x1904 and chr+0x1908 (f32), and the motion frame chr+0x18D8, which advances by
  it;
- the effects clock's step at 0xC0F7D8 and its inverse 0xC0F7D4; the particle containers' dt (ksg2, 0x6387B0);
- any constant an `operand` site points at, any instruction inside a `patch` or `gate` site (the packet lists the
  sites inside each function and the sites that cover a call to it).

Look sites up with the tool, which resolves them to functions:
`uv run python tools/frame_tie_read.py sites 0xFUNCTION ...` and `... callers 0xFUNCTION`.

## Verdicts

Give each candidate one verdict. A function's candidates often share one.

| Verdict | Use it when | Evidence the row must carry |
|---|---|---|
| `frame-tied` | The write accumulates, counts up or down, advances an index or a phase, toggles, or draws a random number (the shared generator's state is 0x140A38C) by an amount that does **not** come from a time value above, once a tick or once a drawn frame, and the result reaches something players see or feel: a timer, a gauge, damage, animation or AI pace, spawn or item odds, a UI pulse, a sound's timing. | The instruction and the unscaled step (`+1 a call`, `x 0.9 a call`, `rand() % 100 < 5 a call`), how the function is reached every tick, and what players would see at 240. |
| `rate-scaled` | It accumulates, but its step comes from a time value above, or a catalogue site covers the instruction, its step constant, or the only path to it. | The time value or the site (`site 0x4433c6 gate once`, `x chr+0x1908 at line ...`). |
| `recomputed` | It stores a value computed afresh from current state: a copy, a transform, a clamp, a lookup, a pointer or list link, an initialisation, a flag set from a present condition. Running it more often gives the same result. Nothing of the stored value depends on how many times this code ran. | What it is computed from. |
| `no-lasting-effect` | Drawing or bookkeeping that players cannot see as game pace: reference counts, render statistics, draw-call counters reset each frame, vertex and command buffers filled for the frame, a balanced push and pop within the call, scratch memory, memory allocator and file or sound stream bookkeeping driven by real time. | What the memory is and where it is reset or consumed. |
| `per-event` | It runs once per event (a button press, a hit landing, an officer defeated, a motion starting, a scene loading), not once a tick, and the event's own rate does not depend on the tick rate. | The condition that makes it an event. If the event is itself tested by a per-tick chance roll or tick counter, the verdict is `frame-tied`. |
| `off-rate` | It runs only outside the true rate: in scenes other than the battle (2) and an event (6), or before the main loop. | The caller chain or the scene that shows it. |
| `pass-through` | A helper that stores what its caller hands it (a setter, a copy, a vector or matrix routine, a list insert) with more callers than you can read. The callers carry the verdict. | The number of callers, and which you checked. |
| `unsure` | You cannot decide from the code within your budget. | What you would need to know. |

Rules that decide the hard cases:

1. **Follow the value, not the instruction.** A plain `mov [x], reg` is frame-tied when `reg` holds the old value
   plus or minus an unscaled step. Read where the stored value comes from.
2. **Setters and helpers: read the callers.** When the function stores an argument or a value computed from one, the
   bug (if any) is in a caller that passes `old value - 1`. For a function with up to about 12 call sites, read every
   caller (`fn.sh`) and judge the function by the worst one, naming it. Above that, `pass-through`.
3. **Judge the whole function, not only its listed rows.** If the function computes a stepped value and hands it to
   another function to store (or steps it in a register across a call), report it: add a `frame-tied` row keyed by
   the VA of the instruction that takes the step, even though the packet did not list it.
4. **A counter that only paces drawing still counts** when players see the pace: a blink, a pulse, a scroll, a
   texture animation, a flashing icon. Report it as `frame-tied` with what is seen. A counter nobody reads, or one
   reset before anything reads it, is `no-lasting-effect`.
5. **Random numbers.** A call to the generator (it multiplies and adds 0x140A38C) every tick is `frame-tied` when
   its result is compared against a chance or picks a timing. A roll made once per event is `per-event`.
6. **"Until" loops and one-shot transitions are fine.** A state machine that waits for a condition and then moves on
   (`if (ready) state = 2`) is `recomputed`: more ticks do not change when the condition becomes true, unless the
   condition is itself a tick count.
7. **Easing toward a target** (`x += (target - x) * k` each tick with a constant `k`, or `x *= 0.9`) is `frame-tied`
   unless `k` comes from a time value or an operand site: it converges faster at 240.
8. **Integer steps of 1 toward a bound each tick** (fade alpha += 8 a frame, a volume ramp) are `frame-tied`.
9. A catalogue site in the function does not clear the whole function: check that it covers *this* instruction's
   step.
10. When the code alone leaves real doubt between `frame-tied` and a fine verdict, say `frame-tied` or `unsure` and
    say why. A missed bug costs more than a false alarm: every `frame-tied` and `unsure` row is read again.

## `touches`

For each row say what the written memory belongs to: `gameplay` (characters, units, projectiles, AI, stage, camera,
timers, saves), `ui` (HUD, menus, minimap, text, fades, sound cues) or `none` (rendering plumbing, allocator,
runtime library, device state). Every `gameplay` and `ui` row gets a second, independent reading.

## Tools (read-only)

- The packet: per function, its candidates with measurements, the catalogue sites in it, its callers and its
  decompile (Ghidra pseudocode: a reading aid).
- `work/ghidra/fn.sh 0xADDR ...` in the main checkout prints other functions' decompiles.
- In the main checkout's `work/ghidra/`: `python3 refs.py ADDR` (who reads or writes a global),
  `python3 rd.py ADDR` (a constant's value).
- `uv run python tools/disasm.py range 0xLO 0xHI` (stock bytes, when the pseudocode is unclear) and
  `... refs 0xADDR`.

## Fences

- Read only. Change nothing in the repository; write only your two output files.
- Start no game, no build, no test run, no Ghidra.
- Judge from the code. Do not read `work/handbacks/`, notes kept outside the repository, `data/true_rate/`, `data/frame_tie/`
  (except this file), the git history or other readers' output: they would stand in for your own reading.

## Output

Write `work/frame-tie-reading/out/<packet>.tsv`, tab-separated, five columns, no header needed:

```
key	verdict	touches	reason	evidence
```

- `key`: a candidate's VA as the packet prints it (`0x4433c6`), or `fn:0x443340` for every candidate of that
  function you give no row of its own.
- `reason`: one short sentence in plain words. `evidence`: the line, site, caller or address that shows it.
- No tabs inside a field. Name game text by id, never quote it.

Write `work/frame-tie-reading/out/<packet>.names.tsv` with a row for each function whose purpose you established
and that the packet showed without a name (six columns: `start`, `name`, `area`, `purpose`, `evidence`, `basis`):
`start` is `0x` and six lowercase hex digits; `name` snake_case, at most 40 characters; `area` one of battle, camp,
results, text, display, sound, input, menu, movie, save, unknown; `purpose` one plain sentence, at most 140
characters; `evidence` is the hand-back line your brief names; `basis` is `inferred`. Skip functions you could not
make out.

End with a reply of at most 12 lines: counts per verdict, every `frame-tied` and `unsure` key with one line each,
and nothing else.
