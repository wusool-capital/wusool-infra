# 0010: Google sign-in replaces Cloudflare Access

Date: 5 Dec 2026 · Status: accepted · Supersedes: the Access parts of 0007 and 0009

## Context
Access gated both Engine hostnames with an email one-time code. The Engine now has its own Google sign-in (AZM-187), so Access added a second login and a second place to manage who may sign in.

## Decision
- The Worker checks the `engine_session` cookie on every request and sends visitors without one to the Toolkit's Google login. The flag that kept Access as the gate is gone.
- The Toolkit accepts only that session. It ignores the `Cf-Access-Jwt-Assertion` header, and the `CF_ACCESS_*` settings are removed.
- The `engine-frontend` stack drops the Access applications, the shared policy and the Cloudflare provider. It keeps the deploy role and the deploy-token secret.
- The deploy job no longer waits for a repository variable. The Worker gates itself, so a merge cannot publish the app without a login.
- The deploy check now needs a redirect to the Google login, and a 401 from `/api/v1/me`.

## Consequences
- A person suspended in `users` loses access on their next request, not after an Access session of up to 24 hours.
- Access's one-time code is gone, so only Workspace accounts on `wusoolcapital.com` can sign in.
- To bring Access back, the stack would need the application and policy again, and the Toolkit would need code to verify its token.
