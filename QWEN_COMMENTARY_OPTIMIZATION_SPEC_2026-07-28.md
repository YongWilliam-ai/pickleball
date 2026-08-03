# Qwen Commentary Optimization Specification

`commentary_plan` v1 is the sole provider input: server, result type, score, next server, optional neutral rhythm, unordered key events, slots, target/max characters, and forbidden inferences. An unattributed key event has neither actor nor chronology.

Hard gates reject invalid/empty/truncated JSON, excess length, hostile punctuation, invented chronology, named action actors, unsupported rhythm, and wrong score. Evidence fidelity must be 2 before selection. Styles vary cadence only: style1 brisk live delivery, style2 restrained play-by-play, style3 professional observation.

Generation is three separate fixed-seed calls at temperature 0.45, with no `top_p`, JSON mode, and saved request/response metadata. TTS may use only the selected text unchanged.
