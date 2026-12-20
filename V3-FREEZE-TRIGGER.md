# TokenCrunch v3 freeze trigger (panel decision, Dec 18, 2026)

**No clean v3 now. The next syntax feature is an explicit v3 — no
third marker, no marker-on-marker.**

Why: v1 + @v2 tags + the quoted-keys marker already carry every
input fail-closed, and a rewrite reopens Python/JS parity and fleet
proof for elegance. The freeze trigger gets the benefit without the
churn: the moment a feature needs syntax the current forms cannot
spell, it is designed once, as v3, with the breaking list below
settled in the same design — not smuggled in piecemeal.

## What counts as a syntax feature (trigger)

- Any new marker, tag meaning, cell grammar, or header grammar.
- Quoted/escaped table header fields.
- Row-level tags (a non-object row in a table), sparse present-masks.
- Streaming/chunked documents, references, or compression dictionaries.

Not triggers (fixable inside the current wire, as fix001.6 proved):
values both shipped decoders already read (-0.0), routing a class
through existing syntax (control keys → quoted keys), caps,
bailouts, named refusals, and app-layer companions.

## Mandatory v3 breaking list

1. **Raw controls everywhere** — no raw C0/DEL/C1 in any position,
   headers included, by grammar rather than planner decline.
   (fix001.6 closed keys; headers decline the table today.)
2. **-0.0 by specification** — sign-aware numbers in the grammar
   and in every equality, not a formatter special case.
3. **Duplicate keys** — refused in the format spec, not only at
   JSON admission.
4. **Lone surrogates** — either an escape that round-trips them
   exactly or a spec refusal; today they are refused at the engine.
5. **Key order** — decide explicitly: preserve per-row order or
   declare header order canonical. Today tables normalize to header
   order and equality compares key sets.
6. **Frozen shared grammar table** — numeric/whitespace/Nd sets
   pinned as data both engines carry, replacing the generated skew
   probe (fix001.6) that watches for Unicode-version drift.
7. **Decoder leniency** — v1 leniencies (case-insensitive literals,
   trailing spaces, CRLF) either specified or dropped, with a
   decoder-version matrix test proving old clients refuse v3 loudly.
8. **Depth/width limits in the spec**, not application constants.
9. **@tags comprehension evidence** — the offline eval fixture
   (tags-comprehension-eval/) run on real seats before v3 leans
   harder on parallel metadata vs inline sentinels.

## Standing refusals, unchanged by v3 talk

Triple-decode stays (FIX-051 caught real newline translation at
final-bytes read-back). Minified JSON stays opt-in/off — it is not a
flag flip (.json naming, verify, TOON-rescue are the author's calls).
Decline-not-corrupt and golden-identical gates are the doctrine any
v3 must also pass.
