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

<!-- impeccable:design-map -->
Name: AI-OCR-maker
Colors: primary: accent #087f8c; neutral: bg #f5f6f8; semantic: warning #98600d; primary: accent-hover #066c77; primary: accent-strong #076672; primary: on-accent #fff; primary: accent-light #e4f3f3 (+25 more in the sidecar)
Spacing: step-gap 6px, page-gap 12px, review-gap 18px
Radius: field 7px, button 8px, viewer 9px, panel 12px, dialog 16px, badge 30px
North Star: "Czech digitization workbench"
Rules:
- The Scan Color Rule. Keep the scan on its white canvas in both themes. Give every overlay outline a white edge outside its box (`scanEdges`) so it reads on black-and-white and color scans.
Don't:
- Don't apply the dark workspace palette to the printed page or recolor the scan overlays with theme tokens.
- Don't use opaque overlay fills or place large labels over printed text.
- Don't wrap the workflow into a second row.
Do:
- Do use the existing 2px focus ring and keep it visible on the step strip, scan viewer, and editable words.
- Do use text, symbols, outlines, or patterns alongside status and overlay colors.
- Do retain the visible source and the current position when the user changes a view or opens a correction.
Components (11): Buttons and fields., Dialogs and messages., Primary action, Secondary action, Destructive action, Project name field, Selected project, Completed workflow step, Exported status badge, Manual review tabs, Word editor
Map: src/ocrmaker/ui/app.css
Full: .impeccable/design-full.md (read a section when you need its detail)
