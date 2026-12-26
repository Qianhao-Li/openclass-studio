# OpenClass Studio development

Keep the local launcher, course storage, and optional model authorization working in fresh and existing Studio installations. Use a separate data directory when testing persistence.

## Expected outcomes and redesign

Before implementation, state what users should gain, the baseline, what must survive, the cost and how to undo the change. Compare keeping, removing, reusing and building. For each capability and meaningful stage, give evidence from the same scenario, including save and reopen, recovery and maintenance costs. Score 0 for failure or regression, 1 for partial delivery, 2 for a demonstrated result. Label missing evidence unverified. Never average away a critical failure. Identify the failed assumption, keep what works, remove or redesign the rest and retest the original case and counterexamples until the goal is met. Stop when further complexity has no proportionate benefit. Keep this review in development, outside teaching requests.

## Version history and workspace cleanup

Use GitHub commits, pull requests and tags for OpenClass and Studio history, including source, lockfiles, build scripts and developer instructions. Restore by verified commit. Keep only the main checkout and active workspaces locally. Never archive old releases as project copies, worktrees, build folders or zip files on developer machines or servers.

After a task, verify that GitHub contains the merged commit and that the temporary checkout is clean and unused. Remove its worktree, dependencies, builds and temporary test files, then check disk usage. Protect running tasks, linked dependencies, unmerged commits, staged, unstaged and untracked files, configuration and data. Retain uncertain cases, record the reason and recheck later. Never force removal.

Servers keep the active release and required shared dependencies. Retire rollback candidates after acceptance once processes and links no longer reference them. Store course data, credentials and recovery backups separately from GitHub and version cleanup.

## OpenClass platform and course format

- Bring platform changes to chat, the Board, sources, history, and course transfers into Studio in the same development task whenever the feature can run locally. Use Studio's existing host and model interfaces.
- Save usable, independently verified board content when an individual illustration, formula, or section needs follow-up. Mark the affected location and keep its review draft outside formal history. Ordinary PDF page references allow the original reader to consult adjacent pages of the same version when needed. Verify the saved board, its resources, and history by reopening the course.
- When RIDOC versions, members, resource references, or compatibility rules change, update both OpenClass readers and writers alongside the [public course profile and converter](https://github.com/Qianhao-Li/agent-package-spec/tree/main/profiles/openclass.lesson).
- Verify both products and the public converter with the same synthetic course. Cover import, save and reopen, history replay, resource integrity, and older supported versions. Record the revisions and verification results in the release notes.

Run `npm run studio:setup` for a new checkout, then run `npm run verify` and the browser tests for the changed behavior. See [README.md](README.md) for the commands.
