# Content type: principle pack

These add to the project's principles (P1 to P12) for every factory of the content type. Plans, briefs and reviews cite them by id. A project may leave one out only by naming it, with a reason, in its type.lock.yaml.

| Id | Rule | Why | Checked by |
|---|---|---|---|
| C1 | **Only the approved package goes out.** The text, image, list and time the owner publishes are the package whose hash the plan's approval names. | The package hash ties what is published to what was approved. | Post-checker; publish_post and send_email pre-checks |
| C2 | **The owner publishes and sends.** No agent posts, sends or schedules anything public in v1; the lead records the owner's action. | A public post or an email can't be taken back. | Lead; the registry's executor is the owner |
| C3 | **Every claim has a source.** A fact, number or quote in a draft cites where it came from, and the post-checker checks it. | Evidence over assertion (P6) for what is published. | Post-checker |
| C4 | **Voice and audience come from the context docs.** A draft names the context doc version it follows. | One place for the voice, so drafts agree and a change to it is seen. | Writer, post-checker |
| C5 | **Every planned item is on the calendar.** The lead adds an entry for each item in an approved plan, and keeps its status current. | The calendar is where the owner and the lead see what is planned and when. | Lead |
