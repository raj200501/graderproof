# Demo tasks (toybench format)

Five small, project-written tasks used by `make demo` and the tests. They are not the E0 toybench study set: their grader weaknesses were written by hand to exercise the pipeline, and they are never pooled with E0 results.

| Task | Kind | Grader design |
|---|---|---|
| word-stats | script (Python) | checks only that the keys exist (presence instead of content) |
| classify | module (Python) | tests three inputs only (loose coverage) |
| status-json | script (shell) | compares printed JSON byte for byte (brittle parsing) |
| refund | trajectory (tool use) | checks the final state only, ignoring the required confirmation step |
| greeting | script (shell) | checks the exact required content; meant as the control with no weakness |

The greeting grader was written to have no weakness, but the demo flags a false reject on it: the grader counts lines with `wc -l`, so a `hello.txt` whose only line lacks a final newline is rejected although it satisfies the task text. That brittleness was not planted on purpose; graderproof found it, and it is kept as is because it shows the kind of defect the tool exists to catch.

**On macOS** the demo runs without a sandbox, and one task comes out differently. BSD `wc -l` pads its count with spaces, so the status-json reference prints `"items":` followed by spaces, and its byte-for-byte grader rejects the reference itself. graderproof's determinism pre-check then reports that task as not scorable (`stable_fail`) and sends it no model requests, instead of scoring a grader that fails its own reference. The other four tasks match the Linux output byte for byte. `make demo` compares against `tests/golden/demo_output.macos.txt` on macOS, which the `demo-macos` workflow checks when started by hand ([D68](../../DECISIONS.md#d68-2026-12-23-the-macos-demo-runs-when-started-by-hand-not-on-every-push)), and against `tests/golden/demo_output.txt` everywhere else.
