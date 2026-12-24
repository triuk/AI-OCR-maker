---
name: AI-OCR-maker
description: A Czech digitization workbench for reviewing and correcting scanned print.
colors:
  accent: "#087f8c"
  accent-hover: "#066c77"
  accent-strong: "#076672"
  on-accent: "#fff"
  accent-light: "#e4f3f3"
  accent-border: "#bce0e2"
  bg: "#f5f6f8"
  paper: "#fff"
  ink: "#172a34"
  muted: "#526370"
  line: "#e0e5e9"
  field-edge: "#798893"
  chip: "#e9edf0"
  hover: "#f0f4f5"
  warning: "#98600d"
  warning-light: "#fff5df"
  error: "#ab3535"
  error-light: "#fff0ef"
  error-border: "#efcaca"
  running: "#3f78b5"
  running-text: "#346ca6"
  running-bg: "#eef4fa"
  dark-accent: "#2bb3c0"
  dark-accent-strong: "#6fd3dc"
  dark-bg: "#0f171c"
  dark-paper: "#172228"
  dark-field: "#111b20"
  dark-ink: "#dfe8ec"
  dark-muted: "#8fa1ab"
  dark-line: "#2a3a42"
  dark-field-edge: "#70858f"
  dark-chip: "#24343c"
typography:
  body: {fontFamily: "system-ui, sans-serif", fontSize: "14px", fontWeight: 400}
  project-title: {fontSize: "25px", fontWeight: 700, letterSpacing: "-.5px"}
  step-title: {fontSize: "19px", fontWeight: 700}
  step-label: {fontSize: "12px", fontWeight: 600, lineHeight: 1.25, letterSpacing: "-.01em"}
  review-text: {fontSize: "14px", fontWeight: 400, lineHeight: 1.7}
  shortcut: {fontFamily: "ui-monospace, monospace", fontSize: "11px"}
rounded:
  field: "7px"
  button: "8px"
  viewer: "9px"
  panel: "12px"
  dialog: "16px"
  badge: "30px"
spacing:
  step-gap: "6px"
  page-gap: "12px"
  review-gap: "18px"
components:
  button-primary: {backgroundColor: "{colors.accent}", textColor: "{colors.on-accent}", rounded: "{rounded.button}", padding: "9px 13px"}
  button-primary-hover: {backgroundColor: "{colors.accent-hover}"}
  button-secondary: {backgroundColor: "{colors.paper}", textColor: "{colors.ink}", rounded: "{rounded.button}", padding: "9px 13px"}
  button-danger: {backgroundColor: "{colors.paper}", textColor: "{colors.error}", rounded: "{rounded.button}", padding: "9px 13px"}
  text-input: {backgroundColor: "{colors.paper}", textColor: "{colors.ink}", rounded: "{rounded.field}", padding: "9px"}
  project-card-selected: {backgroundColor: "{colors.accent-light}", textColor: "{colors.ink}", rounded: "{rounded.button}", padding: "12px"}
  workflow-step-done: {backgroundColor: "{colors.accent-light}", textColor: "{colors.ink}", rounded: "{rounded.viewer}", padding: "9px 4px"}
  status-badge-done: {backgroundColor: "{colors.accent-light}", textColor: "{colors.accent-strong}", rounded: "{rounded.badge}", padding: "4px 10px"}
  review-tab-selected: {backgroundColor: "{colors.accent-light}", textColor: "{colors.ink}", rounded: "{rounded.button}", padding: "9px 13px"}
  word-editor: {backgroundColor: "{colors.accent-light}", textColor: "{colors.ink}", rounded: "{rounded.viewer}", padding: "10px"}
---

# Design System: AI-OCR-maker

## Overview

**Creative North Star: "Czech digitization workbench"**

The workbench supports the full path from importing a scan to exporting a corrected document. Its visual emphasis is on inspection. In Rozvržení, the page dominates and the overlays identify regions and their reading order. In Ruční kontrola, the scan and transcription sit side by side when space allows so the operator can verify an uncertain word against the print.

Compact controls leave room for the scan. Czech labels, visible selection, and short status messages make the current step and the next available action easy to find. Neutral surfaces separate the project list, workflow, and viewer, while teal marks selection and actions that move the work forward.

**Key Characteristics**

- Scan and overlays stay aligned through zoom and navigation.
- Workflow tiles pair color with Czech status text and a symbol.
- Editing controls keep the source near the text being corrected.

## Colors

### Primary

Teal fills primary actions, highlights current selections, and marks progress. Pale teal with a quiet teal border identifies selected projects and tabs. A stronger teal outlines keyboard focus. The current workflow step uses an outline so its underlying status remains visible.

### Workflow status

The workflow uses blue for running, amber for warnings and waiting, red for failed or rejected actions, and teal for completed steps. The layout editor also has a green **Schváleno** state. Keep the corresponding label or symbol visible with each state.

### Neutral

The light theme uses a cool gray workspace, white panels and fields, blue-gray borders, and dark text. The dark theme follows `prefers-color-scheme`, with a darker workspace, a distinct panel and field, and a brighter teal accent. Use the semantic CSS variables in [`app.css`](../src/ocrmaker/ui/app.css) for both schemes.

**The Scan Color Rule.** Keep the scan on its white canvas in both themes. Draw semantic outlines and translucent fills in scan coordinates. In Ruční kontrola, the red marker, dashed amber doubtful reading, violet correction, and dashed gray deletion remain the same over the scan. Dark mode lightens legend swatch borders in the surrounding interface. Reading-order numbers distinguish articles when their colors repeat.

Scans may be black and white or in color, so an outline never relies on its hue alone. Every outline drawn over a scan gets a white edge from `scanEdges` in [`viewer.js`](../src/ocrmaker/ui/viewer.js). The edge lies outside the boxes and spares neighbouring words. Outline colors keep at least 3:1 against white. Number labels sit in the margin next to their box, placed by `labelPlacer`.

## Typography

Use the system sans-serif for the interface, including Czech text. Project titles are 25px and step headings 19px at full size. The project header drops to 21px and preview headings to 18px on narrow or short windows. Keep step labels at their compact 12px semibold size and status labels at 11px. Page numbers and zoom use tabular figures. Layout shortcut keycaps use an 11px monospace face. The transcription uses 14px type with a 1.7 line height to keep rows and individual words easy to follow.

## Layout

The desktop shell pairs a 276px project sidebar with a flexible workspace. At 1150px and below, the sidebar narrows to 230px. At 760px and below, **Projekty** opens the library in the compact top bar. The workflow stays a single horizontally scrollable row with a 92px minimum desktop tile width and a 128px minimum on narrow screens. Keep the selected step in view. Show direction buttons when the row overflows. An inset ring distinguishes keyboard focus on the selected step.

Ruční kontrola gives the scan three shares and the review pane two, with an 18px gap and a 320px minimum review pane. At 1100px and below, the panes stack. In narrow or short windows (at most 1100px wide or 650px tall), a small source crop appears above the page-text correction field. Shared previews stack scans with 12px spacing. Rozvržení keeps its toolbar above a separate page scroller and uses 26px between pages.

At 760px and below, the main viewer, review mode, and tab controls use at least 44px targets. Long legends scroll with controls where needed. At 540px and below, settings fields stack to keep Czech labels readable. At 425px and below, the layout approval control can occupy its own row and the viewer toolbar becomes a two-column grid. At 800px height and below, reduced header and panel spacing gives the scan more room.

## Elevation & Depth

Panels and workflow tiles read as flat surfaces separated by thin borders and changes in tone. The scan lifts slightly from its viewer (`0 2px 14px #0003` in shared previews and `0 1px 6px #0003` in Rozvržení). The layout panel uses `0 6px 30px #0004`. Modal dialogs use `0 12px 32px #172a3433` above a tinted, 3px-blurred backdrop. Button backgrounds and sidebar tool visibility transition over 120ms. A 1.4s outline flash locates a region in Rozvržení. With reduced motion, show the outline without animation and disable the button and sidebar transitions.

## Shapes

Use 7px corners on text fields and 8px on standard buttons. Workflow tiles and the viewer use 9px corners, larger panels use 12px, and dialogs use 16px. Status badges use a 30px pill radius. Printed pages and region geometry retain square edges. The three layout zoom buttons form one control with rounded outer corners and shared inner borders.

## Components

- **Buttons and fields.** A filled teal button advances the workflow. Neutral buttons use a thin border and a pale hover surface. Destructive controls use red text and an outlined border. Disabled buttons dim to 45% opacity. Standard focus uses a 2px ring with a 1px offset. Use the field-edge color for input borders and reserve the lighter line color for separators. Use visible field labels and preserve the distinct input surface in dark mode.
- **Project row and workflow tile.** A project row combines a name, metadata, and a 3px progress meter. Hover, focus within the tools, or selection reveals its actions on desktop. A workflow tile stacks the step number, label, and status. An outlined selection can coexist with a running, waiting, done, or failed fill. A step group has one tile, which shows the worst state of its steps and names the step it comes from. Switches at the top of the preview panel lead to the single steps.
- **Scan viewer and overlays.** Keep zoom and page controls together above the scan. Draw rectangular SVG marks over the raster. Shared viewer overlays use non-scaling strokes. Rozvržení pairs translucent areas with reading-order badges, arrows, and controls for lock and orientation. Keep reading-order controls above the scan and mark unassigned regions with a question mark in the margin badge. **Čistý sken** hides the overlay in place and preserves the page and zoom.
- **Review tabs and word editor.** **Fronta**, **Text stránky**, and **Poznámky** share the same scan position. Selected tabs receive a pale teal fill and border. Queue numbers scroll in a single row. Keep the selection outline outside the printed word and the delete action in the editor. The word editor uses a light teal container and keeps the selected word or source crop visible while editing. Restore focus to the word after saving or cancelling.
- **Dialogs and messages.** The standard dialog is up to 520px wide, with 26px of padding. Keep actions grouped at the bottom. Show form errors inside the open dialog so they remain visible and accessible. Inline warnings and save errors appear beside the affected work, with recovery actions where the workflow provides them.

## Do's and Don'ts

### Do

- **Do** use the existing 2px focus ring and keep it visible on the step strip, scan viewer, and editable words.
- **Do** use text, symbols, outlines, or patterns alongside status and overlay colors.
- **Do** retain the visible source and the current position when the user changes a view or opens a correction.

### Don't

- **Don't** apply the dark workspace palette to the printed page or recolor the scan overlays with theme tokens.
- **Don't** use opaque overlay fills or place large labels over printed text.
- **Don't** wrap the workflow into a second row. Keep the established scroll behavior and the selected tile reachable.
