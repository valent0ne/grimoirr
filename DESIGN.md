# DESIGN.md

Authoritative UI/UX design specification for **Grimoirr**. Keep this document updated whenever visual tokens, pill/badge rules, cover sizes, toolbar patterns, or responsive breakpoints change.

## 1. Principles

- **Dark-first, high-signal:** Low-noise slate surfaces (`--bg`, `--surface`, `--surface-2`) so comic/manga cover art and status cues carry the visual weight.
- **No decorative left-border stripes:** Never use `border-left: 3px` accent stripes on cards, toasts, or navigation items. Use uniform `1px` borders, soft tinted backgrounds, or semantic pills instead.
- **Desktop & mobile parity:** Every workflow (library browsing, filtering, series actions, bulk edits, downloads) must be clean and touch-friendly down to `390px` viewports.

## 2. Semantic Color Tokens

| Meaning | Text | Soft Fill | Border |
|---|---|---|---|
| Primary Accent (Actions / Monitored / Active Nav) | `--accent-text` | `--accent-soft` | `--accent-border` |
| Comics | `#fbbf24` | `rgba(245, 158, 11, 0.14)` | `rgba(245, 158, 11, 0.35)` |
| Manga | `#38bdf8` | `rgba(56, 189, 248, 0.14)` | `rgba(56, 189, 248, 0.35)` |
| Success / Online / Owned | `--ok-text` | `--ok-soft` | `--ok-border` |
| Warning / Downloading | `--warn-text` | `--warn-soft` | `--warn-border` |
| Danger / Error / Manual Action | `--bad-text` | `--bad-soft` | `--bad-border` |

## 3. Unified Pill & Badge System

All inline status/metadata pills share a single geometry so mixed rows (e.g., Series Detail meta row, Library status row) align cleanly:

- **Primary pills (`.badge`, `a.badge-link`, `.media-pill`, `.live-pill`, `.monitor-toggle`):**
  - `height: 26px`
  - `padding: 0 0.625rem`
  - `border-radius: var(--radius-pill)`
  - `font-size: var(--text-xs)`
  - `font-weight: 600`
  - `line-height: 1`
  - `box-sizing: border-box`
  - `white-space: nowrap`
  - Title-case labels (no `text-transform: uppercase`).
- **Secondary tag pills (`.genre-pill`):**
  - Same pill radius & `line-height: 1`, slightly lighter hierarchy: `height: 24px`, `padding: 0 0.6rem`, `font-weight: 500`.

## 4. Cover Image Sizing (Strict 2:3 Aspect Ratio)

| Context | Desktop | Mobile (`<=640px`) |
|---|---|---|
| Library card (`.cover-box`) | `92 × 138px` | `84 × 126px` |
| Series Detail (`.detail-cover`) | `220 × 330px` | `170 × 255px` (centered hero) |
| Add Series results (`.add-result-cover`) | `92 × 138px` | `80 × 120px` |
| Telegram notification cover | `800 × 1000px` (4:5) JPEG with blurred cover backdrop, subtle dark scrim (`0.18`), and centered uncropped cover (uniform Telegram bubble width matching Seerr) | Same |

PDF-to-CBZ conversion prefers lossless extraction of embedded single images; vector/complex pages fall back to **300 DPI** JPEG (quality `92`).

## 5. Toolbars, Overflow Menus & Navigation

- **Active sidebar nav (`.nav-item.active`):** Soft rounded fill (`background: var(--accent-soft); border-color: var(--accent-border); color: var(--text-strong);`).
- **Library header (`.library-header`):** Single header row with `Series` title + compact `#scheduler-badge` (`Auto ON`) on the left, and `Search Wanted` + `+ Add Series` + `⋮ Actions` overflow menu on the right.
- **Filter bar (`.library-filter-bar`):** Segmented media control (`All (N) | Comics (N) | Manga (N)`), search input (with leading icon, inline `×` clear, `Esc` shortcut), and status dropdown.
- **Series Detail hero (`.detail-hero`):** Editorial card with subtle blurred ambient cover backdrop (`.detail-hero-backdrop` scrim fading to `var(--surface)` so contrast stays high while `.detail-header-card` keeps `overflow: visible` for `.action-menu-popover`). Desktop: `220 × 330px` cover left + right info column with bottom-anchored action bar. Mobile (`<=640px`): centered `170 × 255px` poster hero with centered metadata/pills.
- **Mobile button height parity (`<=640px`):** All buttons in `.library-header-actions` and `.detail-actions` share an explicit `height: 40px; min-height: 40px; box-sizing: border-box;` (icon-only buttons are `40 × 40px` with `padding: 0`).

## 6. Tables, Modals & Toasts

- **Downloads table:** Desktop `dl-name-cell` capped at `340px` with single-line ellipsis + `title` tooltip; mobile card view wraps full names with no horizontal scroll clipping. Delete action is icon-only (`btn small icon-btn danger`).
- **Manual search results modal (`.search-results-table`):** Desktop keeps score/proto/size/seed/action `nowrap` with icon-only grab buttons. Mobile (`<=640px`) stacks each release as a flex card with title + `44 × 44px` grab button on top, metadata pills (with explicit `Score` label and singular/plural `seed`/`seeds`) below, and zero horizontal scrolling.
- **Modals:** Every dialog (including `#confirm-modal`) uses the unified `.settings-modal-form` chrome: `.search-modal-head` (title + `×` close button), `.settings-modal-body` (`overflow-wrap: anywhere; word-break: break-word;`), `.settings-modal-actions`.
- **Toasts:** Elevated frosted dark glass (`backdrop-filter: blur(12px)`), uniform `1px solid var(--border-strong)` border, tinted semantic icon badge, `×` dismiss button, hover-to-pause timer, animated bottom progress bar, max 4 stacked.

## 7. Responsive Breakpoints

- **`<=860px`:** Sidebar collapses into a slide-out drawer with backdrop and topbar toggle.
- **`<=640px`:** Library header/filter bar stack cleanly, segmented filter spans 3 equal columns, `.search-input-wrap` resets `flex: none; min-width: 0; width: 100%;` (prevents `flex-basis` inflating height in column flex), volume/download tables transform into card layouts.
