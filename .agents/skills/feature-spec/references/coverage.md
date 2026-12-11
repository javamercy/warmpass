# Coverage

The areas a specification must settle. Mark each area decided, not applicable, or open before you ask anything, and ask only about open ones. The prompts under each area are what experienced analysts check; they are not a script to read out.

## 1. Goal and scope

- Who uses this, in what situation, and what they do today instead.
- What outcome means success, in the user's words.
- Non-goals: the tempting extensions that are out, stated explicitly.
- Is this a full feature, a first version, or an experiment?

## 2. User-visible contract

- The exact invocation: command, arguments, options, defaults, accepted values, and names consistent with existing commands.
- What the user sees for success, for each failure, and for "nothing to do".
- Exit status for each outcome, and whether scripts depend on telling them apart.
- Interactive versus unattended use: may it prompt, and what happens without a terminal?
- Consent: does any step spend money or quota, or change the user's system, and how is approval given?

## 3. Behavior

- The main flow, step by step, as the user experiences it.
- Inputs: valid ranges, empty, missing, duplicate, and very large values.
- Selection and identity: how the user picks the thing to act on, what happens with zero, one, or many matches.
- Ordering and timing: what is captured when, and what happens to changes made meanwhile.
- Running it twice: replace, duplicate, refuse, or report nothing changed?

## 4. Failure handling

For each external step (other programs, files, OS facilities, network):

- What failures are realistic: missing, not logged in, refused, timeout, interrupted, invalid output.
- Which outcome each one is: not attempted, rejected, invalid, unknown, or partial.
- What state is left behind, what the user is told, and how they recover.
- Is a retry ever safe? Who retries?

## 5. Data and compatibility

- What is created, changed, or deleted, where, and in what format.
- What happens to data, files, or installed artifacts that already exist.
- Sensitive content: where it may go, where it must never go (logs, command lines), and who can read it.
- Cleanup: what is removed on success, kept on failure, and never touched.

## 6. Platforms and environment

- Which operating systems, and whether behavior differs on each.
- Versions of external tools: supported range and what happens outside it.
- Environment assumptions: terminal, PATH, user account, network, working directory.

## 7. Verification and acceptance

- How each requirement will be proven: an automated test, or a manual check and who performs it.
- What cannot be tested offline, and what evidence is enough instead.
- What must be true before the feature is called supported.

## 8. Slicing

- What is the smallest end-to-end slice that delivers value?
- Which requirements can wait for later slices, and in what order?
- Which slices depend on others, and which can be built independently?

## Red flags to raise

- Two answers that conflict, or an answer that breaks an existing contract.
- A requirement nobody could test.
- "It depends", "as appropriate", or "handle errors gracefully" without saying how.
- Scope that grows during questioning without a matching non-goal.
- A number stated twice with different values.
