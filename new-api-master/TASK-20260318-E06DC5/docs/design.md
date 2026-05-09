# Design Document

## 1. Goal

Build a driving school operations system that can run fully offline on a standalone machine or LAN, covering operations, finance, review risk control, auditing, and report exports.

## 2. Technical Architecture

- Backend: Flask + Blueprints
- ORM: SQLAlchemy
- Database: PostgreSQL (packaged via schema/init scripts)
- Rendering: Jinja2 SSR
- Interaction: HTMX (local lightweight script)
- Storage: Local filesystem (`instance/uploads`, `instance/exports`)
- Deployment: Docker Compose (single service)

## 3. Layered Design

- `models`: Entity modeling with unified audit fields
- `services`: Business rules, risk control, deduplication, import/export, audit logging
- `routes`: HTTP endpoints and page controllers
- `templates`: List/form/detail views with HTMX partial rendering

## 4. Security and Permissions

- RBAC: Admin / Staff / Instructor / Auditor
- Login security:
  - Auto logout after 30 minutes of inactivity
  - Lock account for 15 minutes after 5 consecutive failed attempts
  - Password complexity validation
- Dual permission control at both button and endpoint levels

## 5. Key Business Strategies

- Finance:
  - Transaction fingerprint deduplication + similarity checks
  - Manual confirmation required before posting when duplicate candidates are found
  - Version snapshots for edits
  - Month-close lock to prevent modifications
  - Two-phase import flow: preview -> confirm
- Reputation:
  - Review rate limiting
  - Automatic moderation for sensitive words
  - Configurable enable/disable status for rating dimensions
  - Manual moderation and dispute arbitration
  - Immutable append-only moderation logs
- Notifications:
  - Users can subscribe/unsubscribe by event type (registration approval, document review, dispute handling, report generation)
  - Per-user hourly send cap (default 5)
  - Hourly aggregation when summary mode is enabled
  - Business-triggered events: account creation, review moderation, dispute arbitration, report generation
- Task Center:
  - `task_items` tracks status/priority/assignee/source event
  - `task_action_logs` records each action (create, assign, status update, note)
  - Role-based permission tiers for view, process, and manage

## 6. Maintainability

- All core rules are centralized in the service layer
- Routes handle only parameter parsing, permissions, and responses
- Supports future expansion for more sites, dimensions, export templates, and rules
- KPI cards support drilldown pages for operational analysis
