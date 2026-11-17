# An AI reads each layout region; word boxes come from the ink; a second AI is the witness

Supersedes ADR 0005: Tesseract is no longer the source of the text. It still reads every region, as the measure of
whether an AI reading is complete.

Step `ocr` (label "Čtení textu") reads every layout region's crop with an AI model (codex gpt-6.1-terra, high effort)
that returns the region's lines with their boxes and its words, each marked "inferred" when the AI did not see it
clearly. The AI's own word boxes are too imprecise to use, so each word box is placed locally from the printed ink
along the AI's lines. A different model (claude sonnet, medium) reads the same crop as text only, beside it; where
the two readings disagree, including a word only one of them has, the word becomes a doubtful reading. The witness's
text never replaces the AI reading; AI reconstruction settles the spot in the print, or manual review does. An
unresolved spot keeps the AI reading's text. Both models are fixed in the code because only this pair was measured;
the project's AI provider setting still governs the other AI steps. A project switch turns AI reading on, on by
default, and is meant to be removed once the method is accepted.

We chose this on the benchmark (benchmark/JOURNAL.md, rounds 2026-11-14 to 2026-11-16; two documents, 16 chosen
regions, three runs): in hard regions the AI reading scored 98.0 / 97.0 / 97.0 % against 90.5 % for the export of the
Tesseract workflow, with 6 / 5 / 6 silent errors against 41. Ink-placed word boxes left 23 bad boxes in the first
document's hard regions against the export's 140. The AI's own marks missed 17 silent errors; the witness caught 14 of
them at 0.09 needless marks per 100 words.

Rejected: the AI's own word boxes (bad, while its line boxes are good); raw Tesseract as the witness (6.9 needless marks
per 100 words, and a narrow version caught almost nothing); falling back to Tesseract for a region the AI failed to
read (a worse text nobody would notice). A region whose answer is invalid or holds fewer than half of the words
Tesseract read confidently (holding a letter or digit, confidence at least the project's doubtful threshold) is read
again, up to five times; then the step pauses with the reason, keeping every region already read, so the user can
rerun it or split the region in Layout. Counting all of Tesseract's words was rejected: on the first real run a
masthead's emblem and outline letters gave Tesseract 16 words, mostly below 50 % confidence, and the AI's right
reading of its 6 words was refused five times. ADR 0001 (faithful transcription) binds both reading prompts.
