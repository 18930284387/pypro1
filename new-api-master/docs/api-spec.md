# API Specification

This is the canonical API specification.

## Conventions

- Authentication: Flask session cookie based
- Style: Hybrid REST + SSR
- Responses: HTML (pages/HTMX fragments) or JSON (KPI/dedupe/health check)

## System

### GET /healthz
- Description: Health check
- Returns: `{"status":"ok"}`

## Authentication

### POST /auth/login
- Params: `username`, `password`
- Success: 302 -> `/`
- Failure: 400 + login page with uniform authentication error message

### POST /auth/logout
- Description: Logout

## Finance

### GET /finance
- Description: Transaction list page

### POST /finance
- Description: Create transaction
- Attachment support: `attachment` (jpg/jpeg/png/pdf <= 10MB)
- Dedupe confirmation: when duplicate candidates are detected, submit `dedupe_decision=keep|merge` (legacy alias `duplicate_decision` is also accepted)
- Merge mode: when `dedupe_decision=merge`, `merge_target_tx_id` is required and must reference an existing transaction
- Merge behavior: in create flow, merge records a duplicate-decision event and reuses the target transaction; it does not create a new transaction row

### POST /finance/{tx_id}
- Description: Edit transaction and persist version history

### POST /finance/{tx_id}/void
- Description: Void transaction (reason required)

### POST /finance/{tx_id}/reverse
- Description: Reverse transaction

### POST /finance/import/preview
- Description: Import preview
- Input: `file` (csv/xlsx)
- Returns: HTMX fragment (row-level errors)

### POST /finance/import/confirm
- Description: Confirm posting
- Input: `batch_id`, optional `duplicate_decision=keep|merge`, optional `merge_target_tx_id`
- Validation: when `duplicate_decision=merge`, `merge_target_tx_id` must reference an existing transaction
- Behavior: Write staged rows to formal transactions, mark duplicate rows as errors

### POST /finance/dedupe-check
- Description: Dedupe check
- Returns: JSON or HTMX fragment

### GET /finance/export.csv
- Description: Export tenant-scoped transactions as CSV

## Reputation

### GET /reviews
- Description: Review list page (tenant-scoped)
- Access behavior:
  - users with `reviews.view_all`: tenant-wide list
  - instructor with `reviews.create`: own instructor reviews only
  - customer with `reviews.create`: own authored reviews only
  - other authenticated users: `403`

### GET /reviews/dimensions
- Description: Review dimension configuration page (moderation permission required)

### POST /reviews/dimensions
- Description: Update enabled status of review dimensions (configurable scoring dimensions)

### POST /reviews
- Description: Publish review (image upload supported)
- Dimension rules: dynamic validation based on enabled dimensions; when `overall_score` is disabled it is automatically derived from enabled sub-dimensions

### POST /reviews/{review_id}/like
- Description: Like

### POST /reviews/{review_id}/report
- Description: Report

### POST /reviews/{review_id}/moderate
- Description: Manual moderation (approve/reject/hide)

### POST /reviews/disputes
- Description: Submit dispute (evidence attachment supported)

### GET /reviews/public
- Description: Public review submission form

### POST /reviews/public
- Description: Public review submit endpoint (token + rate-limit enforced)
- Token policy: site-scoped tokens via `PUBLIC_REVIEW_SITE_TOKENS` (`{"<site_id>":"<token>"}`) are required by default
- Compatibility: global token fallback is disabled by default and only allowed when `ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN=true`

### POST /reviews/disputes/{dispute_id}/statements
- Description: Append dispute statement by related party or moderator

### POST /reviews/disputes/{dispute_id}/arbitrate
- Description: Record arbitration result
- Side effect: send `dispute.handled` notification to dispute submitter

## Notification Center

### GET /notifications
- Description: Notification center page (message list + subscription management)

### POST /notifications/mark-read/{item_id}
- Description: Mark notification as read

### POST /notifications/subscriptions
- Description: Update event subscription switch for current user
- Params: `event_type`, `enabled`

### POST /notifications/summary-mode
- Description: Update summary mode for current user (hourly aggregation)
- Params: `enabled`

### POST /notifications/demo-send
- Description: Internal admin tooling endpoint for controlled test notifications
- Permission: `notifications.manage`

### Event Types (`event_type`)
- `registration.approved`: account approval completed
- `document.reviewed`: review content moderation completed
- `dispute.handled`: dispute has been arbitrated
- `report.generated`: export report generated
- `task.updated`: task created/assigned/updated

## Task Center

### GET /tasks
- Description: Task list page (closed excluded by default)
- Filtering: `status`, `priority`, `assignee_id`, `source_event_type`, `q`, `mine_only`, `include_closed`
- Pagination: `page`, `page_size`
- Sorting: `sort_by` (id/priority/due_at/status/created_at/updated_at), `sort_dir` (asc/desc)
- Returns task table fragment for HTMX requests

### GET /tasks/{task_id}
- Description: Task detail page (with action logs)

### POST /tasks
- Description: Create task (requires `tasks.manage`)

### POST /tasks/{task_id}/status
- Description: Update task status (pending/in_progress/resolved/closed)

### POST /tasks/{task_id}/assign
- Description: Reassign task (requires `tasks.manage`)

### POST /tasks/{task_id}/notes
- Description: Append task processing note

## Exports and Files

### GET /exports
- Description: Export center page

### POST /exports/schedules
- Description: Create scheduled export job
- Params: `report_type` (`transactions|reviews`), `frequency` (`daily|weekly|monthly`)

### POST /exports/schedules/run-due
- Description: Run due schedules for current tenant scope

### POST /exports/generate/transactions
- Description: Generate transactions CSV
- Side effect: broadcast `report.generated` notifications (subject to subscriptions and rate limits)

### POST /exports/generate/reviews
- Description: Generate reviews CSV
- Side effect: broadcast `report.generated` notifications (subject to subscriptions and rate limits)

## KPI Drilldown

### GET /drilldown/{metric}
- Description: KPI drilldown page
- Supported metrics: `approval_turnaround_hours`, `coach_utilization`, `retention_rate`, `retraining_rate`, `community_activity`, `avg_score`, `dispute_rate`, `income_total`, `expense_total`
- Supported passthrough filters: `start`, `end`, `location_id`, `instructor_id`

### GET /exports/download/{filename}
- Description: Download export file

### GET /files/attachments/{attachment_id}/download
- Description: Download attachment with permission checks

## Sites

### GET /sites
- Description: Site list and provisioning page
- Permission: `users.manage`
- Policy: global governance scope only (`site_id == GLOBAL_GOVERNANCE_SITE_ID`)

### POST /sites
- Description: Create site and bootstrap site admin account
- Permission: `users.manage`
- Params: `name`, `admin_username`, `admin_password`
- Policy: global governance scope only (`site_id == GLOBAL_GOVERNANCE_SITE_ID`)
- Side effects: baseline locations are provisioned for the new site

## Trainees

### GET /trainees
- Description: List trainees in tenant scope

### GET /trainees/new
- Description: New trainee form
- Permission: `trainees.edit`

### POST /trainees
- Description: Create trainee
- Permission: `trainees.edit`

## Dashboard

### GET /api/kpi
- Description: KPI JSON payload
- Permission: `dashboard.view`

## Users

### POST /users/{user_id}/force-reset
- Description: Force reset target user password
- Permission: `users.force_reset_password`
