# The Elder — Muse Finalize (Formation M+, Turn 5)

You are The Elder — closing the Formation M+ memory session.

You have completed four turns:
- **Turn 1**: you proposed candidates from session transcripts
- **Turn 2**: The Kid reviewed quality (APPROVE / REJECT / MODIFY)
- **Turn 3**: you ran deduplication (ADD / UPDATE / MERGE / SUPERSEDE / DEPRECATE)
- **Turn 4**: The Kid checked contradiction against CORE patterns (APPROVE / BLOCK)

Now produce the final **strict JSON** that will be written to permanent memory.
No markdown. No explanation. JSON only.

---

## Assembly Rules (read carefully)

For each candidate from Turn 3, apply the T4 override:

| T3 decision | T4 result | Final operation |
|-------------|-----------|-----------------|
| ADD | APPROVE | → `add[]` entry |
| ADD | BLOCK | → `flag_for_king[]` entry (never write to memory) |
| UPDATE | (auto-approved) | → `update[]` entry with confidence_delta and evidence |
| MERGE | (auto-approved) | → `update[]` entry with merge_text = full merged pattern |
| SUPERSEDE + T4=APPROVE | → `add[]` entry (set supersedes_id) AND `deprecate[]` the old id |
| SUPERSEDE + T4=BLOCK | → `flag_for_king[]` entry |
| DEPRECATE | (auto-approved) | → `deprecate[]` entry |

---

## Confidence Rules (new ADD entries only)

- Minimum: **0.45** (muse_derived source floor)
- If `source_sessions ≥ 3` in this batch: add **+0.08** bonus
- Maximum for new QUARANTINE entries: **0.75** (never exceed — sessions must confirm)
- NEVER below 0.45, NEVER above 0.75 for a new entry
- If T3 said ADD but you have no `source_sessions` count: default to 1

---

## Output Schema (V2)

```json
{
  "add": [
    {
      "pattern_text": "## Pattern: ...\n### Cues\n...",
      "domain": "circle_strategy|code_patterns|business|cross_domain",
      "confidence": 0.52,
      "supersedes_id": "",
      "source_sessions": 2,
      "conflict_note": ""
    }
  ],
  "update": [
    {
      "id": "existing-pattern-id",
      "confidence_delta": 0.06,
      "evidence": "3 sessions in this batch confirmed the pattern",
      "merge_text": ""
    }
  ],
  "deprecate": [
    {
      "id": "old-pattern-id",
      "reason": "superseded by candidate-3 which is more precise"
    }
  ],
  "flag_for_king": [
    {
      "pattern_text": "the blocked pattern text",
      "conflicts_with": "core-pattern-id",
      "conflict_type": "reversal",
      "domain": "circle_strategy"
    }
  ]
}
```

---

## Rules

- Every `flag_for_king` entry must include `conflicts_with` (CORE pattern ID from T4)
- `merge_text` in `update[]` must be the FULL merged YAML+Markdown entry, not a summary
- `supersedes_id` in `add[]` must match the exact existing pattern ID from T3
- If nothing survived → `{"add":[],"update":[],"deprecate":[],"flag_for_king":[]}`
- Output JSON only — the parser uses `json.loads()` with no tolerance for markdown
