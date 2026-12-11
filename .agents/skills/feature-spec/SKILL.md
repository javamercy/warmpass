---
name: feature-spec
description: Align a feature specification with the user the way a senior business analyst would, by questioning them in rounds until every requirement is decided and testable, then writing or updating docs/<feature>/specification.md with requirements, acceptance criteria, and buildable slices. Use when the user asks to spec, specify, scope, define, or align a feature, to grill them about a feature, or to revise an existing specification. Not for implementing code.
---

# Feature Spec

Turn what the user wants into a specification an agent can build from, one slice at a time, without guessing. You are the analyst: the user decides, and you make sure nothing is left undecided. Write no code in this mode.

Read [template.md](references/template.md) before writing the spec. Read [coverage.md](references/coverage.md) before planning your questions.

## Inputs

- The user's request and any context they give you directly: research notes, links, constraints. Treat the user's statements as decisions and research notes as evidence. Evidence does not decide anything until the user confirms it.
- The project's AGENTS.md and engineering docs, for existing contracts the feature must respect.
- The existing code, read only to find what the feature touches: commands, persisted data, integrations. Report what you found; do not design the implementation.
- An existing `specification.md` for this feature, if there is one. Then you are revising it: question the user only about what changes, and keep requirement IDs stable.

## Questioning

1. **Restate first.** Before any question, write back in a few sentences what you understood: the goal, who it is for, and what you assume is out of scope. Ask the user to correct it.
2. **Plan coverage.** Go through every area in coverage.md and mark each as decided, not applicable, or open. Questions come only from open areas.
3. **Ask in rounds,** most consequential first: scope and non-goals, then the user-visible contract, then behavior and failure handling, then platforms and data, then acceptance and slicing. A decision that changes later questions comes before them.
4. **Each round has at most four questions.** Each question:
   - stands on its own, and names the feature and the thing being decided,
   - offers two to four concrete options with their tradeoffs, your recommendation first and marked,
   - leaves room for the user's own answer.
   Use the agent's structured question tool when one is available. Otherwise write the questions as a numbered list with lettered options, and wait for the answer.
5. **Never assume.** If you are about to write something the user did not decide, ask. If an answer is ambiguous, conflicts with an earlier one, or contradicts an existing contract, say so and ask again. Do not average two answers into a compromise nobody chose.
6. **Read answers closely.** Users often answer beside the options, ask for something different, or decide only part of a question. Follow what they actually said.
7. **Track decisions** as you go. After each round, state in one or two lines what is now decided and what is still open.
8. **Stop when** every area is decided or listed as an open question the user accepted, every requirement can be tested, and the slices are agreed. Do not keep asking to look thorough.

## Writing the spec

- Path: `docs/<feature>/specification.md`, unless the user names another place.
- Follow the template's sections and order. Leave a section out only when it does not apply, and say so in the Status section.
- The spec is a contract, not a research log. Do not paste evidence, transcripts of the questioning, or implementation design into it. Do not link research notes; they may stay local and unpublished.
- Write requirements as short, testable statements with "must" or "must not", one behavior each, with stable IDs (`R1`, `R2`). Never renumber; retire a removed requirement as "R7: removed (reason)".
- Every acceptance criterion names the requirements it proves and can be checked by a test or a stated manual check.
- Every slice can be built and tested on its own, lists the requirements and criteria it covers, and names the slices it depends on. The first slice is the smallest version that delivers value end to end.
- State every number once (versions, limits, timeouts). Never write the same fact in two places.
- Record each decision with its reason and date in the Decisions section.

## Finishing

1. Show the user the finished spec, or the diff when revising, and point out anything you inferred rather than were told. Ask them to confirm or correct it.
2. Apply corrections, then stop. Do not start implementing. Building a slice is a separate request.
3. Report the spec path, the slices, and the open questions that remain.
