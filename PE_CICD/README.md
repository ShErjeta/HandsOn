# PE_CICD — Python microservice CI/CD

A small FastAPI service and the pipeline that lints, tests, builds, and
deploys it. The app itself (`app/main.py`) is just a health-check endpoint —
it exists to give the pipeline something real to run against, not as the
point of the exercise.

## How it's wired together

Every pull request into `main` runs `lint` and `test`, plus a Docker build —
but that build isn't pushed anywhere yet. It's there purely to catch a broken
Dockerfile before merge, since "the image doesn't even build" is a bad thing
to discover after the fact.

Once something actually merges to `main`, the same jobs run again, but this
time the image gets pushed to GHCR (tagged with both the commit SHA and
`latest`), and a deploy to staging follows automatically via `kubectl`.

If anything in that chain fails — lint, tests, the build, or the deploy — a
single job fires a Slack notification. It doesn't matter which step broke;
there's one place that knows how to talk to Slack.

## Why I built it this way

**Building on every PR but only pushing on merge** felt like the right
split between "fail fast" and "don't pollute the registry." A Dockerfile
typo shouldn't need a merge to surface, but pushing an image for every PR
commit that might get squashed, rebased, or abandoned just leaves junk
tags behind for no benefit.

**I went with ruff instead of flake8.** Mostly because it's one dependency
instead of flake8 plus a handful of plugins to get the same coverage
(bugbear, isort, etc.), and it's just noticeably faster in CI, which adds up
over hundreds of runs. They're functionally interchangeable for what this
exercise needs — if the team already standardized on flake8, swapping it
back in is a two-line change.

**GHCR over ECR or Docker Hub was mostly a pragmatic call for this
exercise.** It authenticates with the token GitHub already gives the
workflow, so there's nothing extra to provision or rotate just to make the
pipeline runnable. If this were actually deploying onto the AWS side of our
infra, I'd swap that login step for ECR with OIDC federation
(`aws-actions/configure-aws-credentials`) instead of long-lived keys — but
that's a change contained entirely to one step, not a rethink of the
pipeline.

**The staging deploy is deliberately generic** — `kubectl set image` plus a
rollout check against a `staging` namespace. The part that matters 
— deploy only happens after a successful push to `main`,
downstream of the build — holds up whether the real step underneath ends up
being `kubectl`, an ECS `update-service` call, or SSH-ing in and running
`docker compose pull`.

**I used a GitHub Environment (`staging`) rather than just a branch
condition** on the deploy job. Functionally it doesn't change much today,
but it gets you a visible deployment URL in the GitHub UI, and it's the
natural place to bolt on required reviewers or a wait timer later without
touching the workflow logic.

**One failure-notification job instead of a Slack step bolted onto every
job.** If we ever want to change what the message looks like, there's one
place to do it. The part that's easy to miss is that `if: failure()` on a
job actually overrides GitHub's default behavior of skipping downstream jobs
once something upstream fails — so this job still runs and can tell you
*which* of `lint`, `test`, `build-and-push`, or `deploy-staging` broke.

**The concurrency group** just cancels a run that's already stale — if you
push two commits to the same branch a minute apart, there's no reason to
let the first run finish.

## Secrets it needs

- `KUBE_CONFIG_STAGING` — base64-encoded kubeconfig for the staging cluster, used by `deploy-staging`
- `SLACK_WEBHOOK_URL` — Slack incoming webhook, used by `notify-on-failure`

`GITHUB_TOKEN` for the GHCR push is provided automatically by Actions —
nothing to set up there.
