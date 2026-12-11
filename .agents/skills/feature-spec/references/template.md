# Specification Template

Copy this structure into `docs/<feature>/specification.md`. Replace the guidance in each section with content. Keep sections short; tables and numbered lists beat paragraphs.

````markdown
# <Feature name>: <one-line outcome>

## Status

| Slice | State | Notes |
|---|---|---|
| S1 <name> | not started | |
| S2 <name> | not started | |

States: not started, in progress, built (tests pass), verified (acceptance criteria checked, including manual checks). Sections left out on purpose: <list, or "none">.

## Problem and goal

Who has the problem, what it costs them today, and what is true when the feature works. Three to six sentences.

## Non-goals

What this feature deliberately does not do, including tempting extensions. One line each.

## User-visible contract

Everything a person, script, or installed job relies on:

- Invocation: commands, arguments, options, defaults, accepted values.
- Output: what goes to stdout and to stderr in each outcome.
- Exit status for each outcome.
- Prompts and consent: when the user is asked, and what happens without a terminal.
- Persisted data and files: what is created, where, its format, and what happens to data that already exists.

## Requirements

Numbered, one behavior each, "must" or "must not". IDs never change.

- **R1.** <The system must …>
- **R2.** <…>

## Failure outcomes

One row per external step. Outcomes: not attempted, rejected, succeeded but invalid, unknown (timeout, interrupt), partial.

| Step | Failure | Outcome | What the user is told | State left behind |
|---|---|---|---|---|
| | | | | |

## Platforms

| Behavior | macOS | Windows | Linux |
|---|---|---|---|
| | | | |

Platform-specific limits and differences, one line each.

## Acceptance criteria

Each one is checkable and names what it proves.

- **AC1** (R1, R2): Given <state>, when <action>, then <observable result>.
- **AC2** (R3) — manual: <steps and expected result, for what tests cannot cover>.

## Slices

| Slice | Delivers | Requirements | Criteria | Depends on |
|---|---|---|---|---|
| S1 | <smallest end-to-end value> | R1–R3 | AC1, AC2 | — |
| S2 | | | | S1 |

## Decisions

| Date | Decision | Reason |
|---|---|---|
| YYYY-MM-DD | | |

## Open questions

Decisions deliberately deferred, each with who decides and what it blocks.

- **Q1.** <question> Blocks: <slice or nothing>.
````

## Writing notes

- A requirement describes observable behavior, not code structure. "Must reject a session ID that does not exist" is a requirement; "must use a repository class" is not.
- Each number lives in one section. Other sections refer to it.
- "Should", "may", "ideally", and "as appropriate" hide undecided choices. Turn each into "must", "must not", or an open question.
- When revising, update Status, add to Decisions, and leave retired requirements in place marked as removed.
