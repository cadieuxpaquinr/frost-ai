---
type: policy
title: Documentation rules
description: Write technical documentation that a reader can verify from a fresh checkout.
---

# Documentation rules

Write for a developer or agent starting with the repository and no conversation history. Give them enough context to locate the implementation, understand a constraint and check the result.

## Technical writing

- Lead with the task or behavior. Name the component that acts, the condition that triggers it and the observable result. Use present tense for current behavior and past tense for a recorded observation.
- Use active voice. Address the reader as “you” in instructions and start steps with a verb. Keep one decision or action per paragraph.
- State the scope where it matters. Name the profile, platform, input mode or revision that changes the answer. Replace “on this machine” and “the latest version” with reproducible details.
- Explain why a constraint matters when it affects a decision. Include the consequence of ignoring it. Omit the development narrative unless it explains an existing limitation.
- Use exact identifiers from the code. Define unfamiliar terms at first use. In FROST, the gui manages inventory and the dev gui runs development workloads.
- Remove promotional claims, rhetorical questions, emoji and filler such as “simply”, “easily” and “obviously”. Replace vague adjectives with a condition, observation or measurement method.
- Use descriptive headings, short paragraphs and lists for independent points. Number steps when order matters. Use tables for comparisons. Reserve bold for UI labels, warnings and resolution markers.

| Vague claim | Verifiable wording |
| --- | --- |
| Replay works correctly. | The [replay fixture](../tests/replay.sh) checks five inventory snapshots with substitute detection and retrieval workers. |
| Recognition is fast. | The [adaptive sampler](operation/profiles.md#adaptive-sampling) selects frames for recognition while capture continues. |
| The system supports Jetson. | The [Jetson guide](setup/arm64.md) describes the installation. GPU execution on Orin still needs hardware validation. |

## Commands and configuration

State prerequisites and the working directory before the first command. Use the repository root unless the guide says otherwise. Put warnings about data loss, credential exposure or billing **before** the affected step. Explain how to preserve existing state.

- Put commands, flags, paths, function names, settings and literal values in backticks. Use the exact UI label for an action.
- Label fenced blocks. Use `shell` for commands, `bash` for Bash-specific syntax, `text` for output and the matching language for configuration or code. Omit prompt characters and separate commands from their output.
- Identify placeholders and use synthetic data. Never include credentials, private camera addresses or personal recordings.
- Give the expected signal of success. For a likely failure, identify the first diagnostic or recovery step. Test examples with isolated storage where they can change inventory.

## Source and evidence

Give each fact one authoritative home. Link to the profile for defaults, the contract for message fields and the relevant guide for procedures. Use relative links to source, tests and related pages. Pin references to other branches to the revision examined.

Separate observed behavior, proposed changes and verified results. State what the evidence covers and what remains unknown. A fixture can verify state transitions. Recognition accuracy requires independent labels. Keep performance targets distinct from results, report comparisons relatively and keep raw benchmark timings in ignored files.

## When to update documentation

Update the affected pages alongside changes to commands, configuration, defaults, installation, models, recognition decisions, inventory states, worker contracts, storage, security or deployment. For internal changes, update any explanation that would otherwise become inaccurate.

Check related guides for stale examples. Correct current instructions in place and preserve historical observations with their original revision. Remove obsolete instructions once their replacement is documented. Update incoming links and indexes when moving a page.

## Bundle and backlog

Use the [Open Knowledge Format 0.3 specification](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md). Put each page under its topic in `docs/`. Give it YAML frontmatter with `type`, `title` and a one-sentence `description`. Match the H1 to the title for GitHub readers. List each page and child index in the containing directory's `index.md`. Only the [root index](index.md) carries index frontmatter.

The [project README](README.md) is the exception for content pages. Start it with the H1 and omit YAML frontmatter. Keep it concise when updating it. Link to the relevant guide for details.

Keep IDs, short task descriptions, priority and workflow status in [TODO.md](../TODO.md). Record the technical detail in the linked page under the same FROST ID. Update that page as an investigation progresses so another session can resume from the last verified finding.

## Issue records

Preserve the original observation, affected revision, reproduction and expected outcome. Separate a suspected cause from a confirmed one. Link relevant code and tests. Record the chosen fix and any remaining limitation when known.

After the regression check passes, replace the open marker with **Fixed on YYYY/MM/DD in commit `<short hash>`.** Use the date and abbreviated hash of the implementation commit. Add the marker in a follow-up commit once the hash exists. Include the check and its outcome.

If a fix is reverted, append the date and reverting commit. If an issue is superseded, link the replacement ID. For other outcomes, start the resolution with `Dropped`, `Superseded` or `Could not reproduce` and record the decision or test conditions. Keep the original evidence available.

## Verify changes

Run the [documentation checks](validation/documentation.md) and inspect the changed Markdown. Review technical claims, examples and warnings against the implementation. Automated checks cover structure and links. They cannot establish that a procedure works on a particular device.
