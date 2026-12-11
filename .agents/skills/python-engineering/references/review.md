# Reviewing Code

Review against the same rules you would follow when writing: SKILL.md, the relevant references, and `python-testing` for tests.

## How to write the review

- Write plain narrative prose. No templates, finding tables, severity scores, or fixed section headings.
- Open with the verdict: whether the code is sound, and the single most important point.
- Be blunt. State each problem plainly with the principle behind it, in one sentence. No hedges such as "you might want to consider".
- Never insult. Praise only when it is specific, as information about what to repeat.
- Order points by consequence: correctness and data loss first, then contract and failure handling, then design, then style.
- Point to the exact file and symbol. Show code when it makes the point faster than words.
- Say plainly what you did not verify, such as behavior on another platform or against a real external tool.

## What to look for

- Behavior: does it do what it claims, including on the failure paths?
- The agent traps in SKILL.md.
- Excess structure as readily as missing structure.
- Failure handling at every external effect, using the failure model in external-effects.md.
- Tests that cannot fail or that only restate the implementation.

Do not review what the project's lint and type tooling already enforces, such as formatting, import order, or unused names.
