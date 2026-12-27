# Solo proof-of-concept scope

Execution decision POC-001. Owner and PoC reviewer: `dvkam`. Accepted by the owner in chat on 20 November 2026.

The current project is an unfunded, solo proof of concept. The owner directed the project to defer jurisdiction, revisit it later, and arrange Mac and physical iPhone access later. Independent specialist review, paid audit bookings, and counsel are not arranged. The owner is the only current human reviewer.

This decision changes the execution scope. It does not amend the preserved v0.5.1 baseline or mark its production gates passed. Published ticket dependencies continue to describe that baseline. PoC investigations can proceed without production staffing, legal advice, or audit bookings. Each investigation must still identify its technical prerequisites and unresolved assumptions before it runs.

## Current work

The agent prepares and reviews changes under the owner's standing instruction, fixes demonstrated findings, and merges reviewed pull requests. `dvkam` retains authority over product and architecture decisions. Agent reviews are development checks, not independent security audits or legal advice.

PoC experiments use test keys and test assets. An experiment can establish that a particular implementation runs, meets a measured local target, or fails a test. A PoC result cannot establish production safety, independent review, regulatory status, or physical iPhone readiness.

## Finish line and order of work

Execution decision POC-002. Accepted by the owner in chat on 27 December 2026, except for the proposed time limits. It adds to POC-001 and changes no baseline decision. [Issue #122](https://github.com/dvkam/kukai/issues/122) holds the full list of checks, the scope limits (test keys, native coins with two exceptions, web only, a simple test login), the work that waits until after M6, and the later milestones M7 to M12, which start only if the owner funds them. This record follows its version of 27 December 2026.

The proof of concept has to show this in one run, with one wallet: in a web wallet built with React, a person creates a wallet with test keys, sends on four test networks, loses the device, recovers, and moves everything out while all project servers are switched off. It is finished with the owner's decision in M6.

| Milestone | Result |
| --- | --- |
| M1 | The Ethereum and Base key is usable in a browser, or work stops and the owner decides whether the plan changes |
| M2 | Browser, signing service and recovery share are really apart |
| M3 | A working choice for custody and recovery. Q-01 and Q-02 stay open until G2. |
| M4a | The new React app, read-only. It may start in `apps/web` once its folder layout is recorded as a decision. |
| M4b | The wallet with keys, as an experiment |
| M5 | Moving everything out without project servers or the project domain |
| M6 | A report, a cost estimate, and the owner's decision to fund, change or stop |

- **Gates stay closed.** All proof-of-concept code that touches keys, signing or recovery stays under `experiments/`, uses test networks only, and is never offered to real users. None of that code moves into the real app or services before G3 passes.
- **tz4 runs alongside.** M6 needs an answer on whether a suitable library exists.
- **Rust** is used for the signing service in the proof of concept. This doesn't decide DEC-015.

### Time limits

No time limit is accepted yet. The owner said that the suggested limits need real-world testing and clarification. The 60 seconds for onboarding in section 4 of the plan are a proposal too.

The steps below are the proposed way to do this. They replace the line in the first version of #122 that set the limits before measuring. The owner has not confirmed them yet.

1. **Define** what is timed, with a clear start and end.
2. **Measure** under realistic conditions: on several real devices, with only the user's part of the work on the device, and over a real network connection as soon as the parts are separate (M2).
3. **Set the limits:** the owner decides them in writing, with a reason.
4. **Test again** with new runs. Only these runs count as passed or failed. A limit is never relaxed afterwards to turn a failed run into a pass.

### The inherited Angular wallet

Decided by the owner on 26 December 2026: it only gets fixes for security problems and possible loss of funds. Work on its design, speed and accessibility stops, because the React app replaces it.

## Deferred dependencies

| Baseline ticket | Current treatment | Condition for resuming |
| --- | --- | --- |
| P0-04, issue #4 | Record solo ownership and unfunded status. Do not invent staffing, funding, or review bookings. | The owner decides to fund or expand the project. |
| P0-05, issue #5 | Jurisdiction and counsel engagement are deferred. Platform research can proceed. No jurisdiction is inferred from the owner's location. | The owner supplies the operating context and requests the legal work. |
| P0-06, issue #6 | Draft proof obligations and technical review rules for PoC work. Specialist acceptance remains unfilled. | The baseline's required specialist review is arranged. |
| P0-07 and later production gates | Keep the baseline verdict blocked or unreviewed. Record PoC evidence separately. | The required evidence and reviewer conditions are met. |
| iOS and device-dependent experiments | Prepare reproducible experiments, but mark physical-device cases unrun. Linux or browser results cannot substitute. | Mac, Xcode, and physical iPhone access are established. |

Questions and risks in the owner register remain open unless a later decision explicitly settles them. Q-15 has no jurisdiction assumption. Q-24 is answered only for the present solo PoC, and remains open for the baseline's funded release scope. No fixed spending limit, custody design, curve admission, or release commitment follows from this decision.
