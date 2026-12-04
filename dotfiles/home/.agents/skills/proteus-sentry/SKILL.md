---
name: proteus-sentry
description: Use when reading Sentry issues, events, stack traces, or linked external issues through the Sentry CLI inside Proteus.
---

Use the installed `sentry-cli` skill for command guidance. Here, Sentry access is read-only.

Read only: list, view, and search issues, events, traces, projects, and their API resources with `--json` output. Do not resolve, unresolve, archive, merge, assign, comment on, or otherwise change Sentry state, and do not send non-GET requests with `sentry api`. Run Seer analysis (`sentry issue explain`, `sentry issue plan`) only when the user explicitly asks for it. These rules are guidance. The CLI acts as the owner's personal Sentry identity with their existing permissions, which can write.

Name the target explicitly as `<org>/<project>`. The login covers one organization, chosen during enrollment, and no default organization or project is saved. If you do not know the slugs, ask, or list them with `sentry org list` and `sentry project list <org>/`. Read linked external issues, such as Jira, with `sentry api organizations/<org>/issues/<issue-id>/external-issues/`.

Do not run `sentry auth login`, `sentry auth logout`, `sentry cli upgrade`, or `sentry init`. Provisioning owns the CLI. If a command exits with an authentication error (exit codes 10–19), ask the owner to run `./enroll sentry` from the Proteus repository in an interactive macOS terminal. The OAuth credential stays inside the VM; never request or print tokens in chat.
