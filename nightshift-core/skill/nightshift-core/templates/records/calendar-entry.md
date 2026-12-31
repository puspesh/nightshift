---
# Template: calendar entry. Fields: schemas/records/calendar-entry.json; path and writer: docs/formats.md.
# Writer: the lead of the area whose scope holds the calendar. Never deleted: cancel sets status cancelled.
id: null  # required; made by ns.py; also the file name
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
calendar: null  # required; the calendar's name as the factory's scope gives it
title: null  # required
start: null  # required; a date (yyyy-mm-dd) or a timestamp with its offset
end: null  # optional; same form as start
status: null  # required; planned | confirmed | done | cancelled
refs: []  # required; task, intake or request ids it belongs to
notes: null
updated_by: null  # required; the role that made the last change
updated_at: null  # required
---

## Example

A filled entry, as `factories/content/calendars/content-calendar/2027-03/content-lead-20270104T093000Z-a1b2.md` would hold it:

```yaml
id: content-lead-20270104T093000Z-a1b2
skill: "0.1.0"
written_at: "2027-01-04T09:30:00Z"
role: content-lead
calendar: Content calendar
title: Publish the spring launch post
start: "2027-03-02"
end: null
status: planned
refs: [spring-launch/v1/T3]
notes: Draft is in review.
updated_by: content-lead
updated_at: "2027-01-04T09:30:00Z"
```
