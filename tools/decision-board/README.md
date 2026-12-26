# Decision board (lead sessions)

One live artifact per table lead: The user's open calls (with images) plus a "Latest renders" strip. The user answers on the page; the lead reads answers, routes them to child sessions, and deletes settled rows. It's curated, so it never accumulates.

- Page: `index.html` (generic; edit the `<title>` and `h1` per table). Publish with capabilities `{db:{}, user:{}, assets:{}}`.
- Images: shrink to ~2000 px JPG, upload with Artifact `asset:true` (`file_paths` batch), and reference the returned `/_blob/<id>` url.
- `questions` docs: `{order, status:"open", topic, title, ask, images:[{url,caption}], options:[{label,hint}], recommend}`. The user's Send sets `status:"answered"`, `answer`, `note`, `answeredAt`.
- `renders` docs: `{order, url, caption}`. Replace these; don't append.
- Each lead turn: ArtifactData query `status == "answered"` -> route -> batch delete (pin `if_version`).
- First live use: TE Ops, 2026-10-28.
