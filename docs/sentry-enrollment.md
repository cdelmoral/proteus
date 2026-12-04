# Sentry enrollment design

Agreed with the owner on 2026-12-04 and implemented through Provisioning and `./enroll sentry`. See the [operating guide](./credentials.md#sentry) for enrollment, recovery, and revocation.

## Why

A scheduled T3 Code job running inside Proteus needs to read Sentry issues from background sessions. Access comes from Credential Enrollment, the same way Jira access comes from `./enroll twg`. The job itself is designed elsewhere and is out of scope here.

## Agreed requirements

- Provision Sentry's agent-oriented CLI, `sentry` ([getsentry/cli](https://github.com/getsentry/cli)), for agents inside Proteus. This is not the legacy `sentry-cli` release and sourcemap tool.
- Use a VM-Local Credential for the owner's personal Sentry identity, mirroring Teamwork Graph Enrollment. The fallback, a Host-Injected read-only auth token, would have needed an ADR amending [ADR 0002](./adr/0002-allow-selected-host-injected-credentials.md). It was not needed.
- Request the CLI's default OAuth scopes and inherit the owner's existing permissions. The owner chose this over the CLI's `--read-only` scope set.
- Intended agent use is read-only: list and view issues, events, stack traces, and linked external issues. The managed `proteus-sentry` skill states this. It is guidance, not a technical boundary, the same stance as TWG.
- Save no default organization or project. The authorization covers one organization, chosen on Sentry's consent screen. Agents name `<org>/<project>` explicitly.
- The CLI must work for background services without shell startup files, through a launcher exposed at `/usr/local/bin/sentry`.

## Provisioning and agent access

Provisioning reads the latest GitHub release, downloads the `sentry-linux-arm64` binary, and verifies it against the SHA-256 digest GitHub reports for that asset. It checks that the candidate launches before replacing the installed binary. The binary lives at `~/.local/share/proteus/sentry/sentry`. The Managed Dotfiles launcher at `~/.local/bin/sentry`, also linked from `/usr/local/bin/sentry`, sets `SENTRY_CLI_NO_UPDATE_CHECK=1` and `SENTRY_CLI_NO_TELEMETRY=1`. Provisioning owns upgrades, and usage data from the owner's login stays out of the CLI's telemetry.

Provisioning then runs `sentry cli setup --no-modify-path --no-completions --quiet`. This installs the skill embedded in the binary into `~/.agents/skills` and `~/.claude/skills` without touching shell files. Provisioning creates `~/.agents/skills` first so that a fresh guest gets the same result as a repeated run. Managed Dotfiles add `proteus-sentry` in the universal, Claude Code, and OpenCode skill locations.

Provisioning does not authenticate.

## Enrollment and credential lifecycle

`./enroll sentry` runs the guest helper in an interactive terminal. The helper checks `sentry auth whoami`. If that check fails, it runs `sentry auth login --force` and checks again. The login uses the OAuth device flow: the CLI prints a `https://sentry.io/oauth/device/?user_code=…` URL and code, the owner opens the URL in the macOS browser, picks the organization, and approves. No callback port forward is needed. A healthy existing login is preserved. A revoked or expired login is replaced.

The completion check is `sentry auth whoami`, not `sentry auth status`: `status` exits 0 for any stored token, even one the server rejects, while `whoami` asks the API. The helper runs it with stdin closed because, given a terminal on stdin, the CLI starts its own interactive login on authentication errors. Enrollment adds no issue reads or other product probes.

The CLI owns credential storage and refresh. Credentials persist across VM stops and Provisioning. A rebuilt VM needs fresh enrollment.

## Verified constraints

Checked 2026-12-04 against getsentry/cli 0.45.0: its source and documentation at that tag, plus the real binary on this ARM64 guest.

- **Distribution.** The [GitHub release](https://github.com/getsentry/cli/releases) ships `sentry-linux-arm64`. Its SHA-256 matches the asset `digest` from the GitHub Releases API, and the asset has a GitHub build-provenance attestation. The official [`cli.sentry.dev/install`](https://cli.sentry.dev/install) script downloads from the same release without verifying a checksum, so Provisioning does not use it. The real Provisioning tasks were run against the live release in an isolated temporary home.
- **Device flow.** Sentry's [OAuth guide](https://docs.sentry.io/api/guides/oauth/) documents the RFC 8628 device flow for headless environments. Device codes last 10 minutes. The CLI waits up to 15 minutes. Run headless, the CLI printed the URL and code.
- **Organization scope.** Per the same guide, an access token reaches only the organization selected during authorization.
- **Token lifetime.** Access tokens expire after 30 days. The CLI refreshes them when a command runs and less than 10% of their lifetime remains. No upkeep helper is needed. Sentry does not document a refresh-token lifetime. If refresh fails, enroll again.
- **Storage.** `~/.config/sentry/cli.db` (SQLite). The CLI creates the directory 0700 and the database 0600. `SENTRY_CONFIG_DIR` overrides the location. An existing legacy `~/.sentry` is used instead. Stored OAuth credentials take precedence over `SENTRY_AUTH_TOKEN`.
- **Background behaviour.** Without a terminal on stdin, authentication errors exit with codes 10–19 and never start a login. See the [exit codes](https://cli.sentry.dev/exit-codes/).
- **Queries.** `sentry issue list <org>/<project> --query … --sort freq|user|date|new|recommended --period <window> --json` passes Sentry search syntax through. That covers `is:unresolved environment:production is:unassigned issue.priority:high`. `sentry issue view <id> --json` includes the latest event, with stack traces under `event.entries[type=exception]`. `sentry issue events` lists events. Linked external issues have no dedicated command; `sentry api organizations/<org>/issues/<id>/external-issues/` reads them. `sentry api` sends any method, which is why read-only is skill guidance only.
- **Logout and revocation.** `sentry auth logout` removes the local credentials only. It does not revoke the authorization on Sentry's side.
