---
tracker:
  kind: gitlab
  provider:
    url: https://gitlab.com
    project: YOUR_GROUP/YOUR_PROJECT
    board_id: 1
    token_ref: keyring:gitlab-personal
    active_columns: []
  active_states: [opened]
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
