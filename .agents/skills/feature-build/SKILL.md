---
name: feature-build
description: Build a named part of a specified feature (one slice, the core, or the whole feature) against its docs/<feature>/specification.md. Acceptance criteria become tests first, work stops at the slice boundary, gaps in the specification go back to the user instead of being decided silently, and the specification's status is updated at the end. Use when the user asks to build, implement, continue, or finish a slice, milestone, core, or part of a feature that has a specification. Use together with python-engineering and python-testing.
---

# Feature Build

Build exactly the part of the feature the user asked for, prove it against the specification's acceptance criteria, and leave the specification telling the truth about what exists. `python-engineering` and `python-testing` govern how the code and tests are written; this skill governs what gets built and how it stays tied to the specification.

## Map the request to slices

- "Build S2" means slice S2. "Build the core" means the first slice. "Build the feature" means every slice that is not yet built, in dependency order.
- When building several slices, finish and report each one before starting the next, unless the user asked you to continue through.
- If the request does not map clearly to slices, ask which slices it means before writing code.
- If the feature has no specification, say so and offer to write one with `feature-spec`. Build without one only if the user explicitly says to.

## Before writing code

1. **Read the whole specification:** Status, the slice's row, its requirements and acceptance criteria, the Decisions, and the Open questions. Requirements outside the slice still constrain it; do not break them.
2. **Check dependencies.** If a slice it depends on is not built, stop and say so.
3. **Check blockers.** If an open question blocks this slice, ask it before starting.
4. **Read the code** the slice touches, as `python-engineering` describes.
5. **State the build plan** in a few lines: the slice, the requirements and criteria it covers, where the code lands, the test for each criterion, and which criteria need a manual check. If the plan needs a choice the specification does not make, ask before building. Otherwise proceed.

## Building

- **Tests first, from the criteria.** Turn each acceptance criterion of the slice into at least one test, written from the criterion's wording, and watch it fail before writing the code. Put the criterion ID at the start of the test's docstring (`"""AC3: …"""`) so status stays traceable.
- **Stay inside the slice.** Implement what the slice's requirements need and nothing from later slices: no stubs, hooks, options, or abstractions for them unless the specification asks for them.
- **Gaps go to the user.** When the specification is silent, ambiguous, contradictory, or impossible to satisfy, stop that part and ask, with concrete options and a recommendation. Record the answer in the Decisions section, and add or amend a requirement with a new ID when it changes behavior. Never decide user-visible behavior silently.
- **Implementation details are yours.** Internal names, module layout, and choices that do not change user-visible behavior need no specification change. Follow the engineering skill.
- **Reality contradicts the specification.** If an external tool, OS, or existing contract behaves differently from what the specification assumes, stop, show the evidence, and propose the specification change. Do not work around it quietly.
- **Manual criteria.** Do not perform real effects to check them, such as running real agents or changing the user's system. List the steps and expected results for the user.

## Finishing

1. Do the finishing steps in `python-engineering`: review your diff, run the check script, and run the affected tests.
2. Check every acceptance criterion of the slice: passed by a test (name it), waiting for a manual check, or not met.
3. Update the specification's Status row:
   - **built** when every automated criterion passes,
   - **verified** only when the user confirms the manual checks, or the slice has none,
   - Notes: what is pending.
4. Update other documentation the slice changes: user-facing docs for new behavior, and the project's engineering docs for a new owner, contract, or platform difference.
5. Report:
   - the slice and its state,
   - each criterion with its result,
   - specification changes you made, and changes you propose but did not make,
   - anything you could not run, such as other platforms or real external tools,
   - which slices are now unblocked.

Then stop. The next slice is a new request.
