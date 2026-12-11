# Design

Decide who owns each decision and which way dependencies point. Keep the structure as small as the problem allows. Agents tend to add layers, so question every new one.

## Ownership

- Every decision has one owner: a validation rule, a platform branch, a file location, the order of a multi-step operation. If two modules make the same decision, one of them will drift.
- **Policy versus translation.** What the feature means (its rules, its prompts, its validation) lives with the feature. How an external tool is invoked and how its output is parsed lives with that tool's integration.
- **Coordination** across several steps or several integrations belongs to the feature's workflow. Integrations never call each other.
- **Wiring at the edge.** One place names the concrete integrations and builds the objects. Choosing an implementation by name is a dict lookup there, not a registry or plugin system.
- **Shared helpers** have one named owner. A helper is shared because a fix must reach every caller, such as subprocess execution or file-location resolution, not because two blocks of code look alike.

## Dependency direction

- Entry point (CLI) → features → integrations. Nothing imports upward.
- Features take plain values and raise application exceptions. The entry point translates input into values and exceptions into messages and exit codes.
- A feature reaches an external system through an interface the feature defines next to its callers, not next to the implementations. That interface exists only when the boundary qualifies (below).
- Opaque external identifiers, such as session ids or job labels, stay opaque to features: pass them along or show them, never parse them.

## When an abstraction earns its place

| Structure | Justified when |
|---|---|
| `Protocol` or ABC | Two current implementations, or a real external boundary (process, OS, network, a file format you don't own) |
| Factory | It makes a real decision, such as picking a platform implementation |
| Class | It owns state or a resource with a lifetime |
| New module | The code has a separate reason to change |
| New package | Several modules share one reason to change and the flat layout is hard to navigate |
| Base class with shared code | Never by default. Prefer composition or a shared function |

"For testability" alone does not justify an interface. Substitute at the real boundary instead.

## Pure core, effects at the edge

Keep decisions such as parsing, computing, and mapping outcomes in pure functions that take values and return values. Put I/O in thin functions around them. The pure part is where the rules are and where tests are cheapest.

## Splitting

- Split a module when it has two reasons to change. A typical case is one module holding both reading and writing for an external format, or two integrations.
- Do not split by length alone. A 600-line module with one reason to change can stay whole.
- Do not create `utils`, `helpers`, or `common` modules. Name a module for what it owns.

## Checking coupling

Take two plausible changes, such as adding another integration of an existing kind or supporting another platform. Count the places each would touch. The answer should be one new module plus one registration at the wiring site. More than that means a decision is spread around. This measures the design. It is not a reason to build either change now.

## Refactoring structure

- List the consumers first: entry points, persisted formats, anything external that invokes the code, and direct imports.
- Move structure and change behavior in separate steps, so each step is easy to verify.
