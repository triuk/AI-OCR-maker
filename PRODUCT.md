# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

The primary user is the project owner, digitizing Czech-language newsletters and other printed documents for their own work. They inspect pages, approve layout and reading order, and resolve uncertain words with the scan in view.

## Product Purpose

AI-OCR-maker turns scanned PDFs into searchable, selectable OCR PDFs and supplementary article Markdown. The PDF preserves the scan images and adds an invisible word-level text layer. Text follows the logical reading order of articles, columns, continuations, and verified tables. The transcription preserves the print, including the publisher’s spelling and mistakes.

## Positioning

The workbench combines AI reading of individual layout regions with word boxes placed locally from the printed ink. A second reading helps identify doubtful words. Layout approval lets the user correct how the page is divided and read before reviewing individual words. The review queue brings the scan crop and surrounding text to the remaining problem spots.

## Operating Context

The Czech-language interface runs in a desktop browser against a local application and project library. A project starts with one source PDF and keeps its step results, interventions, and exports across sessions. Each step preview shows its result over the scan. In **Rozvržení**, the user can correct regions and reading order and approve the document. In **Ruční kontrola**, the user works through unresolved readings and can inspect accepted reconstructions before export.

## Capabilities and Constraints

- The source PDF is the authority on what is printed. The application preserves the original file.
- Layout approval governs later processing. Manual text corrections apply at export. When a rerun would discard edits, show the impact before it proceeds.
- Preserve the document position and zoom when switching previews. Keep unsaved work available through navigation, project refreshes, and save failures.
- Keep scans and reports local during development and verification. Use generated fixtures or a separate scratch library for UI checks.

## Product Principles

1. Keep the scan legible and align overlays to the printed page so every reading and correction can be checked against its source.
2. Measure missing or wrong text, word placement, and reading order against the scan. Preserve legible text exactly and surface uncertainty that remains after reconstruction.
3. Keep the number of actions low in layout approval and manual review. Preserve the user’s place and protect their edits during repetitive work.

## Accessibility & Inclusion

Support both keyboard and mouse for the core desktop workflow, including page navigation, zoom, layout edits, and word corrections. Keep keyboard focus visible and return it to the relevant control or word after editing. Use Czech interface labels and support Czech keyboard input.

## Evidence on Hand

- [Domain glossary](GLOSSARY.md) and [faithful-transcription decision](docs/adr/0001-faithful-transcription.md) define the source of truth and product terminology.
- The [benchmark journal](benchmark/JOURNAL.md) records trials on Czech newsletter scans and the checks for silent errors, word geometry, reading order, and manual review effort.
- The [UI check guide](docs/agents/ui-check.md) documents repeatable Chromium checks with generated PDFs, scripted model responses, and a disposable project library.
