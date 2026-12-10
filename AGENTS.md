# OpenClass Studio development

Keep the local launcher, course storage, and optional model authorization working in fresh and existing Studio installations. Use a separate data directory when testing persistence.

## OpenClass platform and course format

- Bring platform changes to chat, the Board, sources, history, and course transfers into Studio in the same development task whenever the feature can run locally. Use Studio's existing host and model interfaces.
- Save usable, independently verified board content when an individual illustration, formula, or section needs follow-up. Mark the affected location and keep its review draft outside formal history. Ordinary PDF page references allow the original reader to consult adjacent pages of the same version when needed. Verify the saved board, its resources, and history by reopening the course.
- When RIDOC versions, members, resource references, or compatibility rules change, update both OpenClass readers and writers alongside the [public course profile and converter](https://github.com/Qianhao-Li/agent-package-spec/tree/main/profiles/openclass.lesson).
- Verify both products and the public converter with the same synthetic course. Cover import, save and reopen, history replay, resource integrity, and older supported versions. Record the revisions and verification results in the release notes.

Run `npm run studio:setup` for a new checkout, then run `npm run verify` and the browser tests for the changed behavior. See [README.md](README.md) for the commands.
