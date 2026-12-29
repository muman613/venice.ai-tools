# Repository instructions

These instructions apply to the Venice.ai Tools and Suno Music Project suite
and its shared Python modules.

## GitHub issues, worktrees and pull requests

- Before starting a new issue, file it on GitHub. If a matching issue already
  exists, use it. Give each issue its own branch and a unique linked worktree
  outside the primary checkout. Never share a worktree between issues.
- For a later iteration, create a fresh worktree from the existing PR branch
  and check that it includes the latest remote changes.
- At the end of every iteration, commit the issue's changes and push them to
  its PR branch. On the first push, open the PR and link it to the issue.
- After each push, verify that the remote branch contains the published
  commit. Check the worktree for local-only changes and preserve uncommitted
  work and local artifacts before removing it.
- Remove the issue worktree with `git worktree remove` before reporting
  completion, even if the PR remains open. Verify its removal with
  `git worktree list` and keep the branch available for future iterations.
  If safe cleanup is blocked, report the specific blocker and preserve the
  worktree until it can be removed safely.

## Documentation

- Whenever an application or shared module changes, review and regenerate or
  update all affected documentation in the same change. Documentation
  maintenance is part of completing application work.
- Keep `README.md` current with the available tools, entry points,
  installation instructions, features, and user workflows.
- Maintain `docs/PROJECT_OVERVIEW.md` and the applicable user manuals and
  setup guides under `docs/`. Document new applications and link their
  manuals from the README.
- Update `docs/Programming User Manual.md` whenever public module APIs,
  class or function signatures, return values, configuration, or programming
  examples change.
- Regenerate affected screenshots and illustrations when the interface or
  documented workflow changes. Use screenshots of the actual application
  with local fixtures or mocked service responses when possible.
- Verify that instructions, examples, UI control names, file paths, and links
  match the implemented behavior.

## Code documentation

- Include module-level docstrings and document public functions and classes
  in every Python script using docstrings that `pydoc` can display.
- Use Doxygen-style documentation comments in C and C++ code.
- Include descriptive comments in Bash scripts explaining their purpose
  and any steps whose intent is unclear.

## Dependencies and shared resources

- Maintain a single repository-root `requirements.txt` for the Python
  dependencies of every application. Update it when dependencies change.
- Reuse shared functionality from `modules/` across applications.
- Keep saved project formats compatible with existing projects. Handle
  migrations when changing persistent data formats or storage locations.
- Store shared character definitions in
  `~/.local/share/venice-ai-video/characters.json` and character reference
  images in the adjacent `images/` directory. Store project-local character
  definitions in each project's `characters/characters.json` and references in
  `characters/images/`. Keep other application and project media in their
  respective locations.
- Keep API keys, OAuth credentials, user project files, logs, and generated
  private media out of source control.

## Verification

- For application and shared-module code changes, verify the affected entry
  points and run the existing test suite using the application's Python
  virtual environment.
- For headless test runs, use:

  ```bash
  QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests
  ```

- Use local media fixtures and mocked Venice or Suno responses for automated
  tests and documentation screenshots to avoid consuming account credits.
- Review the final diff, documentation, and test results before reporting
  completion.
