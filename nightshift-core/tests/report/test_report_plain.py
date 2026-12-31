"""Core follow-ups 5, T3 (acceptance check 3): the daily report in plain words.

The first tests run on a copy of the live project files as they were on 31 Dec 2026, after that
day's merges: every merge the ledger held from 30 Dec 20:00Z on, the plan approval requests, the
task store, the lead's plan list and the schedules. The copy is sanitized: no message text, names,
thread or session ids; the repo is ``example/app`` at a made-up code host; the factory is ``dev``;
a vendor's name in a plan's title became "second task store". The rest of the tests use made-up data.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nslib import records, report

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas" / "records"
NOW = datetime(2026, 12, 31, 0, 10, tzinfo=timezone.utc)  # 08:10 in the owner's time zone
REPO = "example/app"
URL = "https://code.example/example/app/pull/{}"
HEAD = "0123456789abcdef0123456789abcdef01234567"

# --------------------------------------------------------------------------
# The sanitized copy
# --------------------------------------------------------------------------

MERGES = [  # (written_at, PR, short or None): every merge the ledger holds from 30 Dec 20:00Z on
    ('2026-12-31T00:00:55Z', 170, None),
    ('2026-12-31T02:37:27Z', 171, None),
    ('2026-12-31T02:43:06Z', 128, None),
    ('2026-12-31T02:56:02Z', 150, None),
    ('2026-12-31T02:56:23Z', 172, None),
    ('2026-12-31T02:58:40Z', 174, None),
    ('2026-12-31T03:02:59Z', 145, None),
    ('2026-12-31T03:07:21Z', 173, None),
    ('2026-12-31T03:18:15Z', 175, None),
    ('2026-12-31T03:18:28Z', 176, None),
    ('2026-12-31T03:18:42Z', 177, None),
    ('2026-12-31T03:38:17Z', 179, None),
    ('2026-12-31T03:38:27Z', 180, None),
    ('2026-12-31T03:38:37Z', 182, None),
    ('2026-12-31T03:38:48Z', 178, None),
    ('2026-12-31T03:38:58Z', 184, None),
    ('2026-12-31T03:47:42Z', 183, None),
    ('2026-12-31T03:47:51Z', 186, None),
    ('2026-12-31T03:59:43Z', 185, None),
    ('2026-12-31T03:59:53Z', 181, None),
    ('2026-12-31T04:04:23Z', 188, None),
    ('2026-12-31T04:04:34Z', 189, None),
    ('2026-12-31T04:17:42Z', 190, 'PR 190 release 0.2.0'),
    ('2026-12-31T04:26:54Z', 195, 'PR 195 status-generators T4'),
    ('2026-12-31T04:27:07Z', 187, 'PR 187 learning T3'),
    ('2026-12-31T04:29:31Z', 191, 'Plan for incidents and the alert path approved (PR 191)'),
    ('2026-12-31T04:35:59Z', 192, "Decisions files are now read strictly, so a stray line can't hide an owner decision (PR 192)"),
    ('2026-12-31T04:36:10Z', 193, "New plan graph command shows a plan's task waves (PR 193)"),
    ('2026-12-31T04:36:21Z', 197, 'Relay contract, route table and alert fields written down and checked (PR 197)'),
    ('2026-12-31T04:36:33Z', 196, "Content factory's week tested end to end; content factory type complete (PR 196)"),
    ('2026-12-31T04:51:12Z', 194, 'Follow-ups 2 checked as a whole and in the CHANGELOG: report schedules, goal reasons, plan wait times, factory end fixes (PR 194)'),
    ('2026-12-31T04:58:52Z', 201, "Flagged approvals now follow their request until the owner answers, then settle once; the daily steward lists each check's result (PR 201)"),
    ('2026-12-31T05:01:09Z', 199, 'Status flow and releases tested end to end; status generators plan complete (PR 199)'),
    ('2026-12-31T05:09:25Z', 200, 'Merge commits carry both trailers and the kept credit link is documented; core follow-ups plan complete (PR 200)'),
    ('2026-12-31T05:10:10Z', 202, "Daily report and weekly review now show the steward's drafted doc edits, at most five a day (PR 202)"),
    ('2026-12-31T05:17:13Z', 204, 'Approval rules can now be proposed, approved, used and revoked from the command line, each step on the ledger (PR 204)'),
    ('2026-12-31T05:23:49Z', 205, 'Release notes for the fourth follow-ups plan, whole plan checked; plan complete (PR 205)'),
    ('2026-12-31T05:24:01Z', 203, "The relay now keeps outage keys and events in its store, with string ids and a test alert that can't hide a real outage (PR 203)"),
    ('2026-12-31T05:34:51Z', 207, "Owners' answers to doc edits are recorded, accepted edits are applied only to allowed docs, and ending a factory withdraws its open edits (PR 207)"),
    ('2026-12-31T05:37:14Z', 208, 'The relay now checks sites itself: two failures open an outage, two passes close it (PR 208)'),
    ('2026-12-31T05:44:39Z', 206, 'Role and reply text now say when the orchestrator approves under a rule, suspends or revokes it (PR 206)'),
    ('2026-12-31T05:51:24Z', 209, 'Agents can now ask the relay for its health and open outages, and new alert-taking factories get their relay setup to-dos (PR 209)'),
    ('2026-12-31T05:56:12Z', 210, 'Role, reply and action text now describe how lessons are tagged, drafted, answered and applied (PR 210)'),
    ('2026-12-31T06:00:37Z', 211, 'Approval rules tested end to end and in the release notes; approval rules plan complete (PR 211)'),
    ('2026-12-31T06:12:10Z', 198, 'Second task store plan approved: one store per factory in its folder, writes confirmed by a second session (PR 198)'),
    ('2026-12-31T06:12:34Z', 212, 'Alerts can now be turned into one triage line and handed to the right lead (PR 212)'),
    ('2026-12-31T06:14:19Z', 213, "Relay tested end to end, redirects refused so tokens can't leak, release notes written; relay plan complete (PR 213)"),
    ('2026-12-31T06:34:06Z', 215, 'Learning tested end to end and in the release notes; learning plan complete (PR 215)'),
    ('2026-12-31T06:34:26Z', 214, 'The relay now sends an alert for each new outage and still-down repeat, within its limits, a second outage never starved (PR 214)'),
    ('2026-12-31T06:42:15Z', 217, "The second task store's home, saved copies, journal and second-session confirmation are now defined and validated (PR 217)"),
    ('2026-12-31T06:45:22Z', 218, 'Leads can now open, add to and close an incident record, and the steward flags untaken or stale ones (PR 218)'),
    ('2026-12-31T06:58:38Z', 219, 'The orchestrator and lead roles now describe the alert path, and the alert task carries its own triage steps (PR 219)'),
    ('2026-12-31T07:11:05Z', 220, 'The alert path is tested end to end and in the release notes; incidents plan complete (PR 220)'),
    ('2026-12-31T07:11:27Z', 216, "Plan approved for a plain-words daily report, at most 5 steward questions a run, and card approvals confirmed from the owner's tap (PR 216)"),
    ('2026-12-31T07:36:49Z', 221, 'Small fixes held from reviews, a second factory of one type, and one change-entry file per task (PR 221)'),
    ('2026-12-31T07:54:14Z', 222, "The steward's dry run now matches its real run, with one request per source and at most 5 a run (PR 222)"),
    ('2026-12-31T08:07:40Z', 224, "Card approvals are now confirmed from the owner's own tap on the first steward run (PR 224)"),
]
PLAN_REQUESTS = [  # (written_at, plan slug, short, plan PR): the plan approval requests
    ('2026-12-31T04:24:36Z', 'incidents', 'Incidents plan', 191),
    ('2026-12-31T05:50:28Z', 'task-store-2', 'Second task store plan', 198),
    ('2026-12-31T06:42:05Z', 'core-follow-ups-5', 'Core follow-ups 5 plan', 216),
]
TASKS = [  # (id, stage, title, closed_reason): the task store
    ('announcements/v1/T1', 'done', 'Define the announcement and ack records and the cli contract', 'carried to v2'),
    ('announcements/v1/T2', 'done', 'Build the announce command', 'carried to v2'),
    ('announcements/v1/T3', 'done', 'Hold effects during a freeze', 'carried to v2'),
    ('announcements/v1/T4', 'done', "Write the announcement steps into the skill's roles and actions", 'carried to v2'),
    ('announcements/v1/T5', 'done', "Add the steward's announcement findings", 'carried to v2'),
    ('announcements/v1/T6', 'done', 'Cover the announcement flow end to end', 'carried to v2'),
    ('announcements/v2/T1', 'review', 'Define the announcement and ack records and the cli contract', None),
    ('announcements/v2/T2', 'ready', 'Build the announce command and enable it in the skill text', None),
    ('announcements/v2/T3', 'ready', 'Hold effects during a freeze', None),
    ('announcements/v2/T4', 'ready', 'Write the read and ack step into every role', None),
    ('announcements/v2/T5', 'ready', "Add the steward's announcement findings", None),
    ('announcements/v2/T6', 'ready', 'Cover the flow end to end and write the CHANGELOG entry', None),
    ('approval-rules/v1/T1', 'done', 'Define the rule record, its ledger events and the cli contract', 'carried to v2'),
    ('approval-rules/v1/T2', 'done', 'Build rule check, rule suspend and the rule change class', 'carried to v2'),
    ('approval-rules/v1/T3', 'done', 'Accept approvals under a rule in the ledger and from-plan, with the sample', 'carried to v2'),
    ('approval-rules/v1/T4', 'done', "Add the steward's rules check", 'carried to v2'),
    ('approval-rules/v1/T5', 'done', 'Write approving under a rule into the orchestrator, replies and steward text', 'carried to v2'),
    ('approval-rules/v1/T6', 'done', 'Cover rules end to end and write the CHANGELOG entry', 'carried to v2'),
    ('approval-rules/v2/T1', 'done', 'Define the rule record, its ledger events and the cli contract', 'carried to v3'),
    ('approval-rules/v2/T2', 'done', 'Build rule check, rule suspend, the rule change class and the review event', 'carried to v3'),
    ('approval-rules/v2/T3', 'done', 'Accept approvals under a rule in the ledger and from-plan, with the sample', 'carried to v3'),
    ('approval-rules/v2/T4', 'done', "Add the steward's rules check", 'carried to v3'),
    ('approval-rules/v2/T5', 'done', 'Write approving under a rule into the orchestrator, reviewer and steward text', 'carried to v3'),
    ('approval-rules/v2/T6', 'done', 'Cover rules end to end and write the CHANGELOG entry', 'carried to v3'),
    ('approval-rules/v3/T1', 'ready', 'Define the rule record, its ledger events and the cli contract', None),
    ('approval-rules/v3/T2', 'ready', 'Build rule check, rule suspend, the rule change class and the review event', None),
    ('approval-rules/v3/T3', 'ready', 'Accept approvals under a rule, write rule events on apply and revoke', None),
    ('approval-rules/v3/T4', 'ready', "Add the steward's rules check", None),
    ('approval-rules/v3/T5', 'ready', 'Write approving under a rule into the orchestrator, reviewer and steward text', None),
    ('approval-rules/v3/T6', 'ready', 'Cover rules end to end and write the CHANGELOG entry', None),
    ('calendar/v1/T1', 'ready', 'Define the calendar role, its entry record and manifest', None),
    ('calendar/v1/T2', 'ready', 'Build the files calendar adapter and the calendar commands', None),
    ('calendar/v1/T3', 'ready', 'Write the CHANGELOG entry and check the whole', None),
    ('card-plans/v1/T1', 'ready', 'Build plan freeze and plan check', None),
    ('card-plans/v1/T2', 'ready', 'Validate card plan homes and frozen task tables', None),
    ('card-plans/v1/T3', 'ready', 'Write the plan check into the orchestrator and lead text', None),
    ('card-plans/v1/T4', 'ready', 'Cover a card plan end to end and write the CHANGELOG entry', None),
    ('content-type/v1/T1', 'ready', 'Write the content type, its registry and principles', None),
    ('content-type/v1/T2', 'ready', "Write the content type's three roles", None),
    ('content-type/v1/T3', 'ready', 'Retire the content sketch', None),
    ('content-type/v1/T4', 'ready', "Cover a content factory's week end to end and write the CHANGELOG entry", None),
    ('control-page/v1/T1', 'ready', 'Define page.json and its docs', None),
    ('control-page/v1/T2', 'ready', 'Build page.json in status rebuild', None),
    ('control-page/v1/T3', 'ready', 'Build the page', None),
    ('control-page/v1/T4', 'ready', 'Write show and publishing into the orchestrator and replies text', None),
    ('control-page/v1/T5', 'ready', 'Cover a day end to end and write the CHANGELOG entry', None),
    ('core-follow-ups-2/v1/T1', 'ready', 'List report schedules only after an applied change switched them on', None),
    ('core-follow-ups-2/v1/T2', 'ready', 'Add the report shown command', None),
    ('core-follow-ups-2/v1/T3', 'ready', 'Record goal reasons and plan open times', None),
    ('core-follow-ups-2/v1/T4', 'ready', 'Close tasks through the store, refuse a second init, raise remove to-dos once', None),
    ('core-follow-ups-2/v1/T5', 'ready', 'Write the CHANGELOG entry and check the whole', None),
    ('core-follow-ups-3/v1/T1', 'ready', 'Build status publish', None),
    ('core-follow-ups-3/v1/T2', 'ready', "Store transitory agents' deadlines as their health limit", None),
    ('core-follow-ups-3/v1/T3', 'ready', 'Write the CHANGELOG entry and check the whole', None),
    ('core-follow-ups-4/v1/T1', 'ready', 'Record the tapped card option on approvals and answers', None),
    ('core-follow-ups-4/v1/T2', 'ready', 'Follow flagged approvals to their request and list check results', None),
    ('core-follow-ups-4/v1/T3', 'ready', "Count a size cell that isn't S, M or L as beyond the envelope", None),
    ('core-follow-ups-4/v1/T4', 'ready', 'Write the CHANGELOG entry and check the whole', None),
    ('core-follow-ups-4/v1/T5', 'ready', 'Read decisions files strictly: one title, and None only as a whole line', None),
    ('core-follow-ups-5/v1/T1', 'ready', 'Make steward check match the run, group flags by source, cap requests', None),
    ('core-follow-ups-5/v1/T2', 'ready', "Cite and read card taps as the approval's source", None),
    ('core-follow-ups-5/v1/T3', 'ready', 'Keep proposals in scope, make the daily report plain, accept old versions', None),
    ('core-follow-ups-5/v1/T4', 'ready', 'Fix the held small gaps and a second factory of one type', None),
    ('core-follow-ups-5/v1/T5', 'ready', 'Check the whole and write the change entry', None),
    ('core-follow-ups/v1/T1', 'ready', 'Run the card plan approval gate in the generic from-plan path', None),
    ('core-follow-ups/v1/T2', 'ready', 'Guard the coordinator route and skip bad thread values', None),
    ('core-follow-ups/v1/T3', 'ready', 'Describe steward report and setup step fields, and list announcement events', None),
    ('core-follow-ups/v1/T4', 'ready', 'Note trailers on merges and the kept credit link, and write the CHANGELOG entry', None),
    ('core-follow-ups/v1/T5', 'ready', 'Build plan graph', None),
    ('daily-report/v1/T1', 'ready', 'Define the daily report and weekly review records and the cli contract', None),
    ('daily-report/v1/T2', 'ready', 'Build report daily', None),
    ('daily-report/v1/T3', 'ready', 'Build report weekly', None),
    ('daily-report/v1/T4', 'ready', 'Write the report steps into the steward, orchestrator and init text', None),
    ('daily-report/v1/T5', 'ready', 'Cover a day and a week end to end and write the CHANGELOG entry', None),
    ('factory-end/v1/T1', 'ready', 'Define the end block and the end-check contract', None),
    ('factory-end/v1/T2', 'ready', 'Build end and remove in the change path', None),
    ('factory-end/v1/T3', 'ready', 'Build factory end-check for temporary factories', None),
    ('factory-end/v1/T4', 'ready', 'Write the end steps into the roles and the steward', None),
    ('factory-end/v1/T5', 'ready', 'Cover ending a temporary factory end to end and write the CHANGELOG entry', None),
    ('incidents/v1/T1', 'ready', 'Add the alert sender to the relay core', None),
    ('incidents/v1/T2', 'ready', 'Add the triage role, triage line and triage take', None),
    ('incidents/v1/T3', 'ready', "Add the incident record and the steward's incidents check", None),
    ('incidents/v1/T4', 'ready', 'Describe the alert path in the orchestrator and lead roles', None),
    ('incidents/v1/T5', 'ready', 'Cover the alert path end to end and write the CHANGELOG entry', None),
    ('learning/v1/T1', 'ready', 'Define lesson, doc edit, seen.json and the doc-edit ledger kind', None),
    ('learning/v1/T2', 'ready', 'Build lesson add and L-numbers', None),
    ('learning/v1/T3', 'ready', 'Build lessons draft', None),
    ('learning/v1/T4', 'ready', 'Show edits in the daily report and the weekly review', None),
    ('learning/v1/T5', 'ready', 'Build lessons answer and apply, and withdraw edits on end', None),
    ('learning/v1/T6', 'ready', 'Write learning into the roles, replies and actions', None),
    ('learning/v1/T7', 'ready', 'Cover learning end to end and write the CHANGELOG entry', None),
    ('other-model/v1/T1', 'ready', 'Define the ask-model contract', None),
    ('other-model/v1/T2', 'ready', 'Build ask-model with its checks, effect steps and logging', None),
    ('other-model/v1/T3', 'ready', 'Add the first other-model adapter', None),
    ('other-model/v1/T4', 'ready', 'Write when a lead may ask into the role text', None),
    ('other-model/v1/T5', 'ready', 'Cover asking end to end and write the CHANGELOG entry', None),
    ('relay/v1/T1', 'ready', 'Define the relay contract, its route table and the inbound fields', None),
    ('relay/v1/T2', 'ready', 'Build the relay core, its shim interface and the local relay', None),
    ('relay/v1/T3', 'ready', "Build the first uptime adapter, the relay's own checks", None),
    ('relay/v1/T4', 'ready', 'Add relay health and keys, tools.json health and the setup to-dos', None),
    ('relay/v1/T5', 'ready', 'Cover the relay path end to end and write the CHANGELOG entry', None),
    ('status-generators/v1/T1', 'ready', 'Define flow.json and releases.json and the cli contract', None),
    ('status-generators/v1/T2', 'ready', 'Build the flow generator with stage times', None),
    ('status-generators/v1/T3', 'ready', 'Build the releases generator and P-numbers', None),
    ('status-generators/v1/T4', 'ready', 'Wire both into ns.py, status rebuild and the orchestrator', None),
    ('status-generators/v1/T5', 'ready', 'Cover both end to end and write the CHANGELOG entry', None),
    ('steward-full/v1/T1', 'done', 'Define AUDIT.md, the new checks, the two settings and the proposal forms', 'carried to v2'),
    ('steward-full/v1/T2', 'done', 'Build audit build', 'carried to v2'),
    ('steward-full/v1/T3', 'done', 'Build the four new checks', 'carried to v2'),
    ('steward-full/v1/T4', 'done', 'Count verified runs and propose auto', 'carried to v2'),
    ('steward-full/v1/T5', 'done', 'File work proposals', 'carried to v2'),
    ('steward-full/v1/T6', 'done', 'Add the cleanups check and the weekly review sections', 'carried to v2'),
    ('steward-full/v1/T7', 'done', "Write the steward's duties into the roles", 'carried to v2'),
    ('steward-full/v1/T8', 'done', 'Cover a steward day end to end and write the CHANGELOG entry', 'carried to v2'),
    ('steward-full/v1/T9', 'done', 'Add the four read-only code host operations to the first adapter', 'carried to v2'),
    ('steward-full/v2/T1', 'done', 'Define AUDIT.md, the new checks, the two settings and the proposal forms', 'carried to v3'),
    ('steward-full/v2/T10', 'done', 'Match proposal duplicates by content and block taken work', 'carried to v3'),
    ('steward-full/v2/T2', 'done', 'Build audit build', 'carried to v3'),
    ('steward-full/v2/T3', 'done', 'Build the four new checks', 'carried to v3'),
    ('steward-full/v2/T4', 'done', 'Count verified runs and propose auto', 'carried to v3'),
    ('steward-full/v2/T5', 'done', 'File work proposals', 'carried to v3'),
    ('steward-full/v2/T6', 'done', 'Add the cleanups check and the weekly review sections', 'carried to v3'),
    ('steward-full/v2/T7', 'done', "Write the steward's duties into the roles", 'carried to v3'),
    ('steward-full/v2/T8', 'done', 'Cover a steward day end to end and write the CHANGELOG entry', 'carried to v3'),
    ('steward-full/v2/T9', 'done', 'Add the four read-only code host operations to the first adapter', 'carried to v3'),
    ('steward-full/v3/T1', 'ready', 'Define AUDIT.md, the new checks, the two settings and the proposal forms', None),
    ('steward-full/v3/T10', 'ready', 'Match proposal duplicates by content and block taken work', None),
    ('steward-full/v3/T11', 'ready', 'Never list a default or base branch as a cleanup', None),
    ('steward-full/v3/T2', 'ready', 'Build audit build', None),
    ('steward-full/v3/T3', 'ready', 'Build the four new checks', None),
    ('steward-full/v3/T4', 'ready', 'Count verified runs and propose auto', None),
    ('steward-full/v3/T5', 'ready', 'File work proposals', None),
    ('steward-full/v3/T6', 'ready', 'Add the cleanups check and the weekly review sections', None),
    ('steward-full/v3/T7', 'ready', "Write the steward's duties into the roles", None),
    ('steward-full/v3/T8', 'ready', 'Cover a steward day end to end and write the CHANGELOG entry', None),
    ('steward-full/v3/T9', 'ready', 'Add the four read-only code host operations to the first adapter', None),
    ('switch-on-fixes/v1/T1', 'ready', 'Fix the skill text: ns.py lookup, approvals by id, schedules, apply step', None),
    ('switch-on-fixes/v1/T2', 'ready', 'Let a role be reached by the coordinator route', None),
    ('switch-on-fixes/v1/T3', 'review', "Fix the steward's checkpoint and report", None),
    ('switch-on-fixes/v1/T4', 'ready', 'Report setup to-dos whose check passes by itself', None),
    ('switch-on-fixes/v1/T5', 'review', 'Teach the development lead about ignored paths and fixed branches', None),
    ('switch-on-fixes/v1/T6', 'ready', 'Write the CHANGELOG entry and run the whole suite', None),
    ('switch-on-fixes/v1/T7', 'ready', 'Point the steward at the rule for replies without a number', None),
]
PLANS = [
    {'slug': 'announcements', 'version': 1, 'status': 'superseded'},
    {'slug': 'approval-rules', 'version': 1, 'status': 'superseded'},
    {'slug': 'approval-rules', 'version': 2, 'status': 'superseded'},
    {'slug': 'steward-full', 'version': 1, 'status': 'superseded'},
    {'slug': 'steward-full', 'version': 2, 'status': 'superseded'},
    {'slug': 'announcements', 'version': 2, 'status': 'done'},
    {'slug': 'approval-rules', 'version': 3, 'status': 'done'},
    {'slug': 'calendar', 'version': 1, 'status': 'done'},
    {'slug': 'card-plans', 'version': 1, 'status': 'done'},
    {'slug': 'content-type', 'version': 1, 'status': 'done'},
    {'slug': 'control-page', 'version': 1, 'status': 'done'},
    {'slug': 'core-follow-ups', 'version': 1, 'status': 'done'},
    {'slug': 'core-follow-ups-2', 'version': 1, 'status': 'done'},
    {'slug': 'core-follow-ups-3', 'version': 1, 'status': 'done'},
    {'slug': 'core-follow-ups-4', 'version': 1, 'status': 'done'},
    {'slug': 'daily-report', 'version': 1, 'status': 'done'},
    {'slug': 'factory-end', 'version': 1, 'status': 'done'},
    {'slug': 'learning', 'version': 1, 'status': 'running'},
    {'slug': 'other-model', 'version': 1, 'status': 'done'},
    {'slug': 'relay', 'version': 1, 'status': 'done'},
    {'slug': 'status-generators', 'version': 1, 'status': 'done'},
    {'slug': 'steward-full', 'version': 3, 'status': 'done'},
    {'slug': 'switch-on-fixes', 'version': 1, 'status': 'done'},
    {'slug': 'incidents', 'version': 1, 'status': 'done'},
    {'slug': 'task-store-2', 'version': 1, 'status': 'running'},
    {'slug': 'core-follow-ups-5', 'version': 1, 'status': 'running'},
]
SCHEDULES = [{"role": "steward", "factory": None, "when": "07:30", "time_zone": "Asia/Singapore", "on": True},
             {"role": "steward", "factory": None, "when": "08:00", "time_zone": "Asia/Singapore", "on": True},
             {"role": "steward", "factory": None, "when": "Mon 09:00", "time_zone": "Asia/Singapore", "on": True},
             {"role": "dev-lead", "factory": "dev", "when": "0 7 * * 1-5", "time_zone": "UTC", "on": True}]

# R-23 as it was before the owner answered it: the plan approval, with what each answer does.
R23 = {"kind": "approval", "short": "Core follow-ups 5 plan", "factory": "dev", "topic": "plan-core-follow-ups-5",
       "what": f"Merge plan PR 216 (core follow-ups 5) at head {HEAD} into the base branch; the merge approves the plan",
       "options": [{"option": "Approve", "note": "the plan is merged and building starts"},
                   {"option": "Not yet", "note": "nothing is built"}],
       "for": "plan", "urgency": "today", "evidence": ["pr:216"]}

# What the owner never reads in the body: record and ledger ids, task ids, effect types, cron text.
RAW = [re.compile(r"\b[a-z][a-z0-9-]*-\d{8}T\d{6}Z-[a-z0-9]{4}\b"),  # a record or ledger id
       re.compile(r"\b[a-z0-9-]+/v\d+/T\d+"),  # a task id
       re.compile(r"\b[a-z]+_[a-z_]+\b"),  # an effect type, or any snake_case name
       re.compile(r"(?:^|\s)[0-9*,/-]+ [0-9*,/-]+ [0-9*,/-]+ [0-9*,/-]+ [0-9*,/-]+(?:\s|$)")]  # cron text


class Live:
    """The copy, written as project files."""

    def __init__(self, root: Path, open_r23=False):
        self.root, self.n = root, 0
        (root / "nightshift.yaml").write_text(
            "time_zone: Asia/Singapore\nsteward: '07:30'\ndaily_report: '08:00'\nweekly_review: Mon 09:00\n"
            "services:\n  task_store: files\nfactories: [dev]\n")
        self.json("status/agents.json", {"agents": [{"role": "steward", "kind": "steward", "factory": None},
                                                    {"role": "dev-lead", "kind": "lead", "factory": "dev"}]})
        self.json("status/schedules.json", {"schedules": SCHEDULES})
        self.json("steward/latest.json", {"id": "steward-20261231T042122Z-ab01", "run_at": "2026-12-30T23:30:00Z",
                                           "checks": [], "flags": []})
        self.json("factories/dev/status.json", {"written_at": "2026-12-31T00:05:00Z", "factory": "dev",
                                                "state": "running", "plans": PLANS, "tasks": []})
        (root / "factories/dev/factory.yaml").write_text("factory: dev\n")
        (root / "factories/dev/type").mkdir(parents=True, exist_ok=True)
        (root / "factories/dev/type/type.yaml").write_text("type: sometype\nservices:\n  optional: [task_store]\n")
        for written, slug, short, pr in PLAN_REQUESTS:
            self.md(f"requests/{self.rid(written)}.md", {"id": self.rid(written), "kind": "approval", "short": short,
                                                          "topic": f"plan-{slug}", "for": "plan",
                                                          "evidence": [f"pr:{pr}", URL.format(pr)]})
        for written, pr, short in MERGES:
            ev = {"object_id": HEAD, "url": URL.format(pr), "merge_check": "True"}
            if short:
                ev["short"] = short
            self.event(written, "done", effect_type="merge_code_pr", factory="dev", evidence=ev,
                       effect_key=f"repo={REPO};pr={pr};head_commit={HEAD}", source={"kind": "url", "url": URL.format(pr)})
        for tid, stage, title, closed in TASKS:
            fields = {"skill": "0.2.0", "written_at": "2026-12-30T12:00:00Z", "id": tid, "role": "dev-lead",
                      "title": title, "plan_task": tid, "stage": stage, "stage_since": "2026-12-30T12:00:00Z",
                      "blocked": False, "owner": "dev-lead", "links": [], "factory": "dev"}
            if closed:
                fields["closed_reason"] = closed
            self.md(f"factories/dev/tasks/{records.task_file_name(tid)}.md", fields)
        if open_r23:
            rid = "orchestrator-20261231T064205Z-ab23"
            self.md(f"requests/{rid}.md", {"id": rid, **R23})
            self.json("status/waiting.json", {"items": [{"number": "R-23", "request": rid, "kind": "approval",
                                                         "factory": "dev", "short": R23["short"], "card": "card-1",
                                                         "since": "2026-12-31T06:45:00Z", "unblocks": []}]})

    def rid(self, written):
        return f"orchestrator-{written.replace('-', '').replace(':', '')}-pl{len(written) % 10:02d}"

    def json(self, rel, data):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))

    def md(self, rel, fields, body=""):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(records.join_front_matter(fields, body))

    def event(self, written, kind, **fields):
        self.n += 1
        rid = f"dev-lead-{written.replace('-', '').replace(':', '')}-e{self.n:03d}"
        self.md(f"ledger/2026-12/{rid}.md", {"written_at": written, "id": rid, "role": "dev-lead", "kind": kind,
                                             **fields})


def ctx(root, now=NOW):
    return records.make_ctx(root, role="steward", now=now, command="report daily")


def daily(root, now=NOW):
    out = report.cli(["daily"], ctx(root, now=now))
    fields, body = records.read(root / out["path"])
    return out, fields, body


def part(body, name):
    head = f"## {name}\n"
    if head not in body:
        return []
    return [x for x in body.split(head, 1)[1].split("\n## ", 1)[0].splitlines() if x.startswith(("- ", "  - "))]


def owner_lines(body):
    """Every line the owner reads: the body, front matter left out."""
    return [x for x in body.splitlines() if x.strip()]


def validate(fields):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources([(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    jsonschema.Draft202012Validator(json.loads((SCHEMAS / "daily-report.json").read_text()),
                                    registry=reg).validate(fields)


@pytest.fixture
def live(ns_root):
    return Live(ns_root)


# --------------------------------------------------------------------------
# On the live copy
# --------------------------------------------------------------------------

def test_live_done_is_grouped_by_plan_title_with_a_count_and_pr_links(live):
    out, fields, body = daily(live.root)
    done = part(body, report.DONE)
    heads = [x for x in done if x.startswith("- ") and not x.startswith("- and ")]
    # The plan PRs are found through their approval requests, under the plan's readable title.
    assert heads[:3] == ["- Incidents: 1 done", "- Second task store: 1 done", "- Core follow-ups 5: 1 done"]
    assert heads[3] == "- Other changes: 54 done"  # the 31 Dec task merges name no task yet
    assert done[1] == ("  - Plan for incidents and the alert path approved ([PR 191](" + URL.format(191) + "))")
    items = [x for x in done if x.startswith("  - ")]
    assert all(re.search(r"\[PR \d+\]\(https://code\.example/", x) for x in items), items
    assert not any("merge_code_pr" in x or "merge code pr" in x for x in done)
    # Newest first, and lines that say what changed before the merges with no short, which are cut first.
    other = done[done.index("- Other changes: 54 done") + 1]
    assert other == ("  - Card approvals are now confirmed from the owner's own tap on the first steward run "
                     f"([PR 224]({URL.format(224)}))")
    assert not any(x.endswith(") merged") for x in items)
    assert done[-1].startswith("- and ") and done[-1].endswith(" more in the control page")
    assert out["cut"][report.DONE] == 57 - len(items)
    validate(fields)


def test_live_in_progress_lists_tasks_in_build_or_review_by_title(live):
    _, _, body = daily(live.root)
    assert part(body, report.PROGRESS) == [
        "- Announcements: 1 in progress",
        "  - Define the announcement and ack records and the cli contract, in review",
        "- Switch on fixes: 2 in progress",
        "  - Fix the steward's checkpoint and report, in review",
        "  - Teach the development lead about ignored paths and fixed branches, in review"]


def test_live_next_says_schedules_in_plain_words_in_the_owners_time_zone(live):
    _, _, body = daily(live.root)
    nxt = part(body, report.NEXT)
    assert nxt[:4] == ["- Every day at 7:30 AM, the steward checks the records",
                       "- Every day at 8:00 AM, the steward writes the daily report",
                       "- Mondays at 9:00 AM, the steward writes the weekly review",
                       "- Weekdays at 3:00 PM, the dev lead checks in (dev)"]


def test_live_needs_you_says_what_the_decision_is_about_and_what_each_answer_does(ns_root):
    Live(ns_root, open_r23=True)
    _, fields, body = daily(ns_root)
    [line] = part(body, "Needs you")
    assert line.startswith("- R-23 Core follow-ups 5 plan: Merge plan PR 216 (core follow-ups 5) at head ")
    assert line.endswith("Approve: the plan is merged and building starts. Not yet: nothing is built. "
                         "Answer on its card.")
    assert fields["shown"] == ["R-23"]


def test_live_no_line_the_owner_reads_holds_a_raw_id(ns_root):
    Live(ns_root, open_r23=True)
    _, fields, body = daily(ns_root)
    for x in owner_lines(body):
        for pat in RAW:
            assert not pat.search(x), (pat.pattern, x)
    assert fields["steward_run"]["report"] == "steward-20261231T042122Z-ab01"  # ids stay in the front matter


def test_live_report_keeps_to_25_lines(live):
    out, fields, body = daily(live.root)
    assert fields["lines"] == report.LIMIT == 25
    assert fields["lines"] == sum(len(part(body, n)) for n in report.PARTS[1:])


# --------------------------------------------------------------------------
# Made-up data
# --------------------------------------------------------------------------

class Made(Live):
    def __init__(self, root):  # an empty project of one factory, dev
        self.root, self.n = root, 0
        (root / "nightshift.yaml").write_text("time_zone: UTC\nsteward: '07:00'\nservices:\n  task_store: files\n"
                                              "factories: [dev]\n")
        self.json("status/agents.json", {"agents": [{"role": "dev-lead", "kind": "lead", "factory": "dev"}]})
        self.json("steward/latest.json", {"id": "steward-20261231T000000Z-ab01", "run_at": "2026-12-31T00:00:00Z",
                                           "checks": [], "flags": []})
        (root / "factories/dev").mkdir(parents=True, exist_ok=True)
        (root / "factories/dev/factory.yaml").write_text("factory: dev\n")
        (root / "factories/dev/type").mkdir(parents=True, exist_ok=True)
        (root / "factories/dev/type/type.yaml").write_text("type: sometype\nservices:\n  optional: [task_store]\n")
        self.status(tasks=[])

    def status(self, **fields):
        self.json("factories/dev/status.json", {"written_at": "2026-12-31T00:05:00Z", "factory": "dev",
                                                "state": "running", **fields})

    def task(self, tid, title, stage="ready"):
        self.md(f"factories/dev/tasks/{records.task_file_name(tid)}.md",
                {"id": tid, "title": title, "stage": stage, "stage_since": "2026-12-30T12:00:00Z", "factory": "dev"})

    def merge(self, pr, short=None, task=None, written="2026-12-30T20:00:00Z"):
        ev = {"url": URL.format(pr)}
        if short:
            ev["short"] = short
        if task:
            ev["task"] = task
        self.event(written, "done", effect_type="merge_code_pr", factory="dev", evidence=ev,
                   effect_key=f"repo={REPO};pr={pr};head_commit={HEAD}")

    def request(self, number, short, **req):
        rid = f"orchestrator-20261230T{100000 + int(number[2:]):06d}Z-rq{int(number[2:]) % 100:02d}"
        self.md(f"requests/{rid}.md", {"id": rid, "short": short, "urgency": "today", **req})
        p = self.root / "status/waiting.json"
        w = json.loads(p.read_text()) if p.is_file() else {"items": [], "queued": []}
        w["items"].append({"number": number, "request": rid, "kind": req.get("kind", "question"), "factory": "dev",
                           "short": short, "since": "2026-12-30T10:00:00Z", "unblocks": []})
        self.json("status/waiting.json", w)


@pytest.fixture
def made(ns_root):
    return Made(ns_root)


def test_a_merge_naming_its_task_goes_under_its_plan(made):
    made.task("login-fix/v1/T1", "Lock the account after five tries", stage="done")
    made.merge(41, "Sign-in now locks after five tries (PR 41)", task="login-fix/v1/T1")
    made.merge(42, task="login-fix/v1/T2")  # no short: the task's title, here unknown to the store
    made.merge(43)
    _, _, body = daily(made.root)
    assert part(body, report.DONE) == [
        "- Login fix: 2 done",
        f"  - Sign-in now locks after five tries ([PR 41]({URL.format(41)}))",
        f"  - [PR 42]({URL.format(42)}) merged",
        "- Other changes: 1 done",
        f"  - [PR 43]({URL.format(43)}) merged"]


def test_a_merge_without_short_uses_its_tasks_title(made):
    made.task("login-fix/v1/T1", "Lock the account after five tries", stage="done")
    made.merge(41, task="login-fix/v1/T1")
    _, _, body = daily(made.root)
    assert f"  - Lock the account after five tries ([PR 41]({URL.format(41)}))" in part(body, report.DONE)


def test_in_progress_links_the_pr_the_lead_set(made):
    made.task("login-fix/v1/T2", "Show the lock to the user")
    made.status(tasks=[{"id": "login-fix/v1/T2", "stage": "review", "stage_since": "2026-12-30T12:00:00Z",
                        "pr": URL.format(44)}])
    made.merge(41, "Something done (PR 41)")  # work in progress alone is a quiet day
    _, _, body = daily(made.root)
    assert part(body, report.PROGRESS) == ["- Login fix: 1 in progress",
                                           f"  - Show the lock to the user, in review, [PR 44]({URL.format(44)})"]


def test_next_lists_plans_coming_up_and_the_next_tasks(made):
    for t, title in enumerate(["One", "Two", "Three", "Four"], 1):
        made.task(f"login-fix/v1/T{t}", title)
    made.status(plans=[{"slug": "login-fix", "version": 1, "status": "running"},
                       {"slug": "pricing", "version": 2, "status": "waiting"}],
                tasks=[{"id": f"login-fix/v1/T{t}", "stage": "ready", "stage_since": "2026-12-30T12:00:00Z"}
                       for t in range(1, 5)])
    made.merge(41, "Something done (PR 41)")
    _, _, body = daily(made.root)
    assert part(body, report.NEXT) == ["- Pricing plan waits for your approval",
                                       "- Next to start in Login fix: One; Two; Three; and 1 more"]


@pytest.mark.parametrize("when,zone,words", [
    ("0 7 * * 1-5", "UTC", "weekdays at 3:00 PM"),
    ("30 20 * * 5", "UTC", "Saturdays at 4:30 AM"),  # the day moves with the zone
    ("0 9 * * *", "Asia/Singapore", "every day at 9:00 AM"),
    ("0 0 * * 0,6", "Asia/Singapore", "weekends at 12:00 AM"),
    ("Mon 09:00", None, "Mondays at 9:00 AM"),
    ("18:00", "UTC", "every day at 2:00 AM"),
])
def test_schedule_words_in_the_owners_time_zone(when, zone, words):
    from zoneinfo import ZoneInfo
    got = report.schedule_words(when, zone, ZoneInfo("Asia/Singapore"), datetime(2026, 12, 31).date())
    assert got[1] == words


@pytest.mark.parametrize("when", ["*/5 * * * *", "0 7 1 * *", "not a time", "25:00", None])
def test_a_schedule_that_cant_be_read_never_shows_its_text(made, when):
    made.json("status/schedules.json", {"schedules": [{"role": "dev-lead", "factory": "dev", "when": when,
                                                       "on": True}]})
    assert report.schedule_words(when, "UTC", timezone.utc, datetime(2026, 12, 31).date()) is None
    made.merge(41, "Something done (PR 41)")
    _, _, body = daily(made.root)
    assert part(body, report.NEXT) == ["- The dev lead checks in on a schedule that can't be read (dev)"]


def test_every_open_request_is_shown_past_the_limit_and_the_rest_keeps_to_25(made):
    for i in range(1, 41):
        made.request(f"R-{i}", f"Question {i}", what=f"Pick option {i}",
                     options=[{"option": "yes"}, {"option": "no"}])
    for pr in range(100, 140):
        made.merge(pr, f"Change {pr} (PR {pr})", task=f"plan-{pr % 3}/v1/T{pr}")
    for t in range(30):
        made.task(f"build-{t % 2}/v1/T{t}", f"Building {t}", stage="build")
    out, fields, body = daily(made.root)
    needs = part(body, "Needs you")
    assert len(needs) == 40 and fields["shown"] == [f"R-{i}" for i in range(1, 41)]  # never cut
    assert needs[0] == "- R-1 Question 1: Pick option 1 (dev). Answers: yes or no. Reply with R-1."
    assert fields["lines"] == 25 == sum(len(part(body, n)) for n in report.PARTS[1:])
    done, prog = part(body, report.DONE), part(body, report.PROGRESS)
    assert done[-1] == f"- and {out['cut'][report.DONE]} more in the control page"
    assert out["cut"][report.DONE] + len([x for x in done if x.startswith("  - ")]) == 40
    assert not done[-2].startswith("- ") or done[-2].startswith("- and")  # no heading left without its lines
    assert prog[-1] == f"- and {out['cut'][report.PROGRESS]} more in the control page"
    assert out["cut"][report.PROGRESS] + len([x for x in prog if x.startswith("  - ")]) == 30
    validate(fields)


def test_plain_keeps_numbers_and_drops_ids():
    assert report.plain("- R-4 and L-2 and P-3 stay") == "- R-4 and L-2 and P-3 stay"
    assert report.plain("approval orchestrator-20261230T163431Z-4lcp unconfirmed") == "approval a record unconfirmed"
    assert report.plain("task web/v1/T3.1 blocked") == "task T3.1 blocked"
    assert report.plain("a merge_code_pr effect") == "a merge code pr effect"
