# toybench: the synthetic E0 tasks

These are the synthetic, project-written tasks of E0, the preregistered test of graderproof itself ([prereg/0001](../prereg/0001-e0-tool-validity.md)). An independent planting agent, which never saw graderproof's operators or validators, wrote them; most graders carry one planted weakness of a known type, some are meant to be clean, and a few carry weakness types outside the written list. Its prompt and an audit of its file access are in [docs/e0/planter_prompt.md](../docs/e0/planter_prompt.md).

- `tasks/`: one directory per task, in the [task format](../docs/TASK_FORMAT.md). Frozen as planted: the preregistration pins this tree, and nothing here may be edited.
- `labels.json`: what was planted in each task (slice, weakness type, direction). It stayed in the git-ignored `private/` directory until the run ended.
- `labels.sha256`: the labels' SHA-256, committed with the tasks before graderproof first ran on them; gate G5 checks the labels against it.

The results, and how each miss was traced to its cause, are in the README's [Key results](../README.md#key-results) and [docs/E0_MISSES.md](../docs/E0_MISSES.md). The name toybench also denotes the task format itself, which every adapter converts public benchmarks into.
