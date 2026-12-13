# API overview

The full, always-current schema is the generated OpenAPI document: run the backend and open **`/api/docs`**.

## Conventions
- All routes sit under `/api/v1`.
- JSON bodies are validated strictly; unknown fields give 422.
- "Auth" means a session cookie is required. Requests that change state also need `X-CSRF-Token`.
- Errors look like `{"detail": "..."}`, and validation errors add `errors: [{loc, msg}]`.
- Resources you're not allowed to see return 404, not 403.

## Auth: `/auth`
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/auth/register` | – | 201 `{user, csrf_token}`; sets the cookie. 409 if the e-mail or handle is taken. 429 when rate-limited. |
| POST | `/auth/login` | – | 401 on bad credentials, 429 when rate-limited. Rotates the session. |
| POST | `/auth/logout` | ✓ | 204 |
| GET | `/auth/me` | ✓ | `{user, csrf_token}` |
| PUT | `/auth/consent` | ✓ | Research participation opt-in. |
| POST | `/auth/delete-account` | ✓ | `{password, confirm: "DELETE"}` → 204 |
| POST | `/auth/verify-email` | – | `{token}` from the e-mailed link → 204; 400 if invalid, expired or already used. |
| POST | `/auth/resend-verification` | ✓ | 204; at most 3 e-mails per hour. No-op when already verified. |
| POST | `/auth/password/forgot` | – | `{email}` → always 202 (does not reveal whether the account exists). Sends a 1-hour, single-use reset link; an unclaimed study profile gets a claim link instead. |
| POST | `/auth/password/reset` | – | `{token, new_password}` → 204. Signs out every session and marks the e-mail verified. |
| POST | `/auth/password/change` | ✓ | `{current_password, new_password}` → `{user, csrf_token}`. Signs out other sessions, issues a new session and CSRF token. 401 on a wrong current password. |
| POST | `/auth/claim/start` | – | `{email}` → always 202. Sends a 24-hour claim link if the address has a study-form profile without a login. |
| POST | `/auth/claim/info` | – | `{token}` → `{display_name, handle, email_hint}` (does not use up the token). |
| POST | `/auth/claim/complete` | – | `{token, password, handle?, accept_terms}` → `{user, csrf_token}`; signs in. 409 if the handle is taken (the link stays valid). |

E-mailed links carry the token in the URL fragment (`/verify-email#token=…`, `/reset-password#token=…`, `/claim#token=…`). Only its SHA-256 digest is stored (`email_tokens`, TTL-indexed). Registering with the e-mail of an unclaimed study profile returns 409 and sends a claim link. `user.email_verified` is part of every user object, and the admin role needs a verified e-mail.

## Profiles: `/profiles`
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/profiles/me` | ✓ | Your profile plus completion. |
| PUT | `/profiles/me` | ✓ | Returns the normalised profile and the alias decisions applied. |
| GET | `/profiles/vocabulary` | – | Canonical skills, proficiency anchors, suggested roles. |
| GET | `/profiles/{id}` | ✓ | Public view (never e-mail or slots). 404 if hidden, unless you share a team. |

## Projects and teams: `/projects`
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/projects` | optional | Filters `q`, `opportunity_type`, `skill`, `status`, `mine`; paginated with `limit`/`offset`. |
| POST | `/projects` | ✓ | 201. The creator becomes a member. |
| GET | `/projects/{id}` | optional | Includes `viewer` (your relationship to the project). |
| PUT | `/projects/{id}` | owner | Must send the current `version`; 409 if stale. |
| GET | `/projects/{id}/coverage` | ✓ | Per-requirement coverage and the weighted overall (Eqs. 2–3). |
| GET | `/projects/{id}/recommendations` | owner | Ranked candidates with features, contributions, structured and text explanations, pool summary, omitted features, active weights, and `arm`. In the `ranked_only` experiment arm (only when `EXPERIMENT_ENABLED` and the database is `EXPERIMENT_DB`), scores, features, explanations and `team_coverage` are `null`; the order is unchanged. |
| | `?mode=balanced\|independent` | | With `MARKET_BALANCING` on, `balanced` (the default) lists first the candidates featured to this team by the min-cost-flow assignment across all open teams. Each candidate carries `featured`, `demand` (other teams ranking them in their top 5) and `score_rank`. `independent` is pure score order. Scores and explanations are identical in both modes. |
| GET | `/projects/{id}/recommendations/set?k=2&lam=0.5` | owner | Joint suggestion for k open slots (greedy submodular, at least (1−1/e) of optimal): members with marginal coverage gain and the skills they cover, the skills still open, and a comparison with the independent top-k. Returns `available: false` in the `ranked_only` arm. |
| GET | `/intake/status` | public | `{open}`: whether the study form accepts submissions (`INTAKE_ENABLED`, never on `assembl_demo`). |
| POST | `/intake/student` | public, rate-limited | Study sign-up from `/join-study`: e-mail, name, college, consent, and a profile (`ProfileIn`). Written to `intake_students`, never to an account. |
| POST | `/intake/team` | public, rate-limited | Team requirement form: contact e-mail, member e-mails, college, consent, and a project (`ProjectIn`). Written to `intake_teams`. |
| POST | `/projects/{id}/invitations` | owner | `{candidate_id, role?, message?}` |
| POST | `/projects/{id}/invitations/by-handle` | owner | Invite existing teammates. |
| POST | `/projects/{id}/join-requests` | ✓ | |
| GET | `/projects/{id}/invitations` | owner | |
| DELETE | `/projects/{id}/members/{uid}` | owner, or the member themselves | Removes a member, or lets them leave. |
| GET | `/projects/{id}/history` | member | Membership change history. |

## Invitations: `/invitations`
- `GET ?box=received|sent&status=` lists them.
- `POST /{id}/accept`, `POST /{id}/decline` and `POST /{id}/cancel` respond. A 409 means the team is full, the invitation was already answered, or the student is on another team for the same event.

## Conversations: `/conversations`
- `GET` lists conversations with unread counts. `POST {user_id}` gets or creates a direct conversation.
- `GET /{id}/messages?before=&limit=` returns history. `POST /{id}/messages {body, client_id?}` sends (429 when rate-limited). `POST /{id}/read` marks it read.

**Socket.IO** (path `/socket.io`, same cookie):
- Client to server: `message:send {conversation_id, body, client_id}`, acknowledged with `{ok, message|error}`; and `conversation:read`.
- Server to client: `message:new`, `invitation:new`, `invitation:update`, `team:update`.

## Research: `/research`
- **Any signed-in user:** `GET /status`, `GET /runs`, `GET /runs/{id}`.
- **Admin:**
  - `POST /evaluate` returns 202.
  - `GET /scenarios`.
  - `POST /scenarios/import` takes a list of scenario JSON objects.
  - `POST /scenarios/synthetic`.
  - `POST /scenarios/{id}/packet` builds a rating packet.
  - `POST /raters/{uid}` grants the rater role.
- **Rater:** `GET /judging/tasks`, `GET /judging/{scenario}` (anonymised, shuffled per rater), `POST /judging/{scenario} {ratings: {C01: 0..3}}`.

## Other
- `GET /dashboard` (auth required).
- `GET /health` and `GET /health/ready`.
