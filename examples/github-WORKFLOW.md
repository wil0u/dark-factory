---
tracker:
  kind: github
  provider:
    repository: YOUR_OWNER/YOUR_REPOSITORY
    token_ref: keyring:github-personal
    active_labels: [dark-factory]  # Recommandé : seules les issues portant ce label sont lançables.
  active_states: [open]
  terminal_states: [closed]
polling:
  interval_ms: 30000
agent:
  handoff: local_review
validation: []
---
Implement {{ issue.identifier }}: {{ issue.title }}

{{ issue.description }}

Follow the repository's instructions and validate the changes. Work locally in this
workspace, do not publish branches or modify tickets. Summarize the result for review.
