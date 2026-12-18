# Colour Inventory — Task 12

Every raw `#rrggbb` hex colour found outside `web/palette.css` has been
replaced with `var(--token)`. This document lists each distinct hex, how many
occurrences it had across the site, and which palette token it became.

New semantic tokens added to `web/palette.css` (light theme):

| Token | Hex | Meaning |
|---|---|---|
| `--input-border` | `#C3CFC2` | input and control borders |
| `--chip-bg` | `#EDF2EC` | neutral chip / badge background |
| `--caution-text` | `#8A5A00` | dark amber text on amber tints |
| `--surface-hover` | `#F1F4EF` | subtle panel hover state |

---

## Replacements by palette token

### Brand / structure

| Hex | Token | Occurrences | Notes |
|---|---|---|---|
| `#0B5F44` | `var(--forest)` | 25 | primary brand green |
| `#12211A` | `var(--ink)` | 12 | body text |
| `#44514A` | `var(--muted)` | 20 | secondary text |
| `#5C6B62` | `var(--soft)` | 50 | tertiary text |
| `#DCE4DA` | `var(--line)` | 5 | borders |
| `#E9EEE6` | `var(--line2)` | 2 | lighter borders |
| `#F7F8F4` | `var(--bg)` | 2 | page background |
| `#FFFFFF` | `var(--panel)` | 7 | panel background |
| `#FAFBF6` | `var(--panel-2)` | 3 | panel variant background |
| `#08251A` | `var(--forest-dark)` | 4 | dark brand green |
| `#127A56` | `var(--forest-2)` | 6 | brand green variant |
| `#10503A` | `var(--forest-3)` | 3 | dark brand green variant |
| `#07402E` | `var(--forest-ink)` | 2 | text on brand tint |
| `#E9F4EE` | `var(--forest-100)` | 0 | (available, unused) |
| `#CBE5D7` | `var(--forest-200)` | 0 | (available, unused) |

### Data (direction) — data only, never decoration

| Hex | Token | Occurrences | Notes |
|---|---|---|---|
| `#0A8A4B` | `var(--green)` | 80 | advance / up |
| `#0A6B3A` | `var(--green-ink)` | 2 | dark green text |
| `#EFFAF3` | `var(--green-100)` | 3 | green tint background |
| `#BFE7CE` | `var(--green-200)` | 0 | (available, unused) |
| `#D93A4A` | `var(--red)` | 52 | decline / down |
| `#A12A38` | `var(--red-ink)` | 1 | dark red text |
| `#FFF3F4` | `var(--red-100)` | 4 | red tint background |
| `#F6CDD2` | `var(--red-200)` | 3 | lighter red tint |
| `#D97706` | `var(--amber)` | 20 | caution / pending |
| `#8A4B00` | `var(--amber-ink)` | 3 | dark amber text |
| `#FFF8EB` | `var(--amber-100)` | 5 | amber tint background |
| `#F3DFB6` | `var(--amber-200)` | 0 | (available, unused) |

### Brand red (crimson / accent)

| Hex | Token | Occurrences | Notes |
|---|---|---|---|
| `#A8172A` | `var(--crimson)` | 11 | brand red accent |
| `#7E1020` | `var(--crimson-ink)` | 1 | dark crimson text |
| `#FBEDEE` | `var(--crimson-100)` | 0 | (available, unused) |
| `#F1C9CE` | `var(--crimson-200)` | 3 | crimson tint background |

### New semantic tokens

| Hex | Token | Occurrences | Notes |
|---|---|---|---|
| `#C3CFC2` | `var(--input-border)` | 16 | input borders |
| `#B7C6B9` | `var(--input-border)` | 2 | secondary control borders |
| `#CDD8CB` | `var(--input-border)` | 2 | muted input borders |
| `#EDF2EC` | `var(--chip-bg)` | 10 | neutral chip background |
| `#EFF3EE` | `var(--chip-bg)` | 3 | muted chip background |
| `#E4EAE1` | `var(--chip-bg)` | 3 | subtle chip background |
| `#8A5A00` | `var(--caution-text)` | 5 | dark amber text |
| `#B45309` | `var(--caution-text)` | 2 | dark amber text |
| `#F1F4EF` | `var(--surface-hover)` | 7 | subtle panel hover |
| `#EAF3EC` | `var(--surface-hover)` | 2 | green-tinted hover |
| `#FDF1E3` | `var(--surface-hover)` | 2 | amber-tinted hover |
| `#FFF1F4` | `var(--surface-hover)` | 2 | red-tinted hover |

### Normalised near-matches (typos corrected to nearest token)

| Hex | Token | Occurrences | Notes |
|---|---|---|---|
| `#0B8A4B` | `var(--green)` | 100 | off-by-one digit from `--green` #0A8A4B |
| `#FFF` | `var(--panel)` | 15 | 3-digit shorthand for white |
| `#8A4B08` | `var(--amber-ink)` | 2 | off-by-two from `--amber-ink` #8A4B00 |

### Grouped rare values (1–2 files each, mapped by meaning)

| Hex | Token | Occurrences | Notes |
|---|---|---|---|
| `#B3122F` | `var(--crimson)` | 11 | stale/warn state (crimson variant) |
| `#EDF1EB` | `var(--line2)` | 2 | layout-row border |
| `#8FD9AE` | `var(--forest-ink)` | 2 | text on tint |
| `#65a30d` | `var(--amber)` | 2 | score colour |
| `#FFF5F7` | `var(--red-100)` | 1 | red tint background |
| `#3A4657` | `var(--muted)` | 1 | neutral border |
| `#12402F` | `var(--forest-dark)` | 1 | dark green variant |
| `#F4F7F1` | `var(--panel-2)` | 1 | panel tint background |
| `#0B6B3A` | `var(--green-ink)` | 1 | dark green text |
| `#FEF3F4` | `var(--red-100)` | 1 | red tint background |
| `#F6CBD2` | `var(--red-200)` | 1 | red tint background |
| `#9B1B30` | `var(--crimson-ink)` | 1 | dark crimson text |
| `#EEF4EE` | `var(--green-100)` | 1 | green tint background |
| `#000` / `#000000` | `var(--ink)` | 6 | pure black |
| `#C2410C` | `var(--amber)` | 1 | dark orange |
| `#C8344A` | `var(--red)` | 1 | red variant |
| `#D92D45` | `var(--crimson)` | 1 | crimson variant |
| `#DC2626` | `var(--red)` | 1 | red variant |
| `#DC2645` | `var(--red)` | 93 | decline colour (near `--red`) |
| `#7C5CE6` | `var(--ink)` | 2 | purple outlier → neutral ink |
| `#93C5FD` | `var(--ink)` | 2 | blue outlier → neutral ink |
| `#4A554C` / `#4A5A50` | `var(--muted)` | 4 | gray variants |
| `#5F6D64` | `var(--soft)` | 4 | gray-green variant |
| `#7C8A80` / `#8A9690` / `#8A978E` / `#8FA79A` / `#A3ABA1` / `#BEAD` / `#C7CEC5` | `var(--muted)` / `var(--soft)` | 14 | gray variants |
| `#5FCF9B` / `#5CBF86` / `#7CC79C` / `#BEE3CD` / `#CFE0D6` / `#D9F2E4` / `#F0FAF4` / `#E9F6EF` | `var(--green-100)` | 12 | green tint variants |
| `#F2A2AA` / `#F3C2CC` / `#FBE3E8` | `var(--red-100)` | 8 | red tint variants |
| `#F0D9A8` / `#FFF8EA` / `#F7EBD3` / `#E8B77A` | `var(--amber-100)` | 10 | amber tint variants |

---

## Verification

- `python3 tools/check_colours.py` → exit 0 (zero raw hex outside `palette.css`)
- 18 files modified, 1089 insertions / 1089 deletions (pure replacements)
- `web/palette.css` unchanged in structure; 4 new semantic tokens added
