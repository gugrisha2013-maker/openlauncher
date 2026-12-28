# Code signing policy

OpenLauncher is a free, open-source (MIT) Minecraft launcher maintained by
gugrisha2013-maker. Releases are built automatically by GitHub Actions from
this public repository and published on GitHub Releases.

We plan to apply to the SignPath Foundation free code-signing program for
open-source projects so that Windows builds are Authenticode-signed and are
not blocked by Smart App Control. Free code signing provided by SignPath.io,
certificate by SignPath Foundation.

Roles: author, reviewer and approver — gugrisha2013-maker (sole maintainer).
Every signing request requires manual approval by the maintainer.

Privacy: OpenLauncher has no telemetry and no accounts. It only connects to
Mojang/Microsoft, Modrinth and GitHub (update check) to download game files,
mods and launcher updates.

## SignPath application checklist

- [x] Public repository, MIT license (OSI-approved, no dual licensing)
- [x] Automated builds in GitHub Actions, releases already published
- [x] Functionality documented in README
- [x] Code-signing policy on this page, privacy position stated above
- [ ] MFA enabled on the maintainer's GitHub account (required by SignPath)
- [ ] Application submitted at https://signpath.org/apply
- [ ] After approval: install SignPath GitHub App, create project and
      signing policy, add SIGNPATH_API_TOKEN secret, add signing step to
      the release workflow (workflow edit needs the GitHub web UI)
