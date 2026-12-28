# Evaluation lab

Test the project agents, a saved agent, a team workflow or an evidence graph against the same frozen documents and case facts. The evaluator checks expected evidence and the reference answer **after** execution. It never passes the answer key into the search or writing prompt.

## Choose what to evaluate

Use **Agent or team** to choose the target for the next run. You can also open a saved version in **Builder → Versions** and choose **Evaluate**. Check the selected version before running the suite.

| Target | What runs for each question |
| --- | --- |
| **Project agents** | The project workflow runs once per selected retrieval method. BM25, Dense, Hybrid and GraphRAG change how the workflow searches. |
| Saved agent | The selected version from **Builder → Agents** runs once with its saved instructions, model and tools. |
| Saved evidence graph | The selected version from **Builder → Workflows → Evidence graph** runs once with its saved model and retrieval settings. Its memory branch receives no live notes or learned routes. |
| Saved team workflow | The selected version from **Builder → Workflows → Team workflows** runs once, following its own routing and agent assignments. |

For **Project agents**, **Inference** defaults to **Project models** when the coordinator, writer or reviewer has a model assigned. Choose a specific profile to use it for all three roles, or choose **Offline** for rule-based scheduling and source excerpts. If you include the product Ask chain, **Project models** uses its Chain writer assignment independently, even when the three agent roles are offline. **Offline** turns off inference for both. The choice stays in effect across runs. You can change the role assignments under **Settings → Models**.

Saved versions keep their own settings. Frozen suites exclude private memory, MCP calls, waits and human approvals. To test a workflow that uses these features, save a version using only steps that can run against the frozen sources.

## Compare two runs

1. In **Evaluate**, choose **Create suite**. Use the current project, the sources in the selected investigation, or files alone. Whole-project evaluation includes individual site records or carrier quotes in workspaces that expose them. The agent view can have fewer sources because it selects records for the current question. Select **Generate draft**.
2. Inspect the proposed question, expected sources and reference. Expand a document to check the underlying text. **Edit label** changes the answer key or required steps. To test abstention, deselect all documents and clear the reference. You can also add a question or import a JSON file.
3. Save the version. **Review & approve** records a reviewer’s name and time. A person who authored a manual label must use a different reviewer. Review names are self-reported. There is no identity service. Revisions preserve unchanged approvals. Changing a case clears its approval. Earlier versions stay available.
4. Run either **Draft labels** or **Reviewed labels**. Each report covers one group. Use drafts for exploration. Hold out separately written, reviewed questions for measuring changes. The English generator uses sentence patterns, masked facts, alternate wording, shared entities, absent details and modified identifiers. It can infer the wrong question or miss another acceptable source.
5. Choose **Agent or team** and check the model settings. Under **Configure**, use **Start at question** and **How many questions** to test a smaller range. For project agents you can also choose methods, retrieval score floor, graph depth or the current workflow order. Start the evaluation and follow its progress. Experiments run without session notes and leave ordinary investigations and business records unchanged.
6. In **Results**, check the recorded model calls. Switch among retrieval, answers and agent metrics. Filter to failures, then inspect the case’s ranked sources, citations, claim-level evidence, tool sequence and timing. Open **Inspect this label** to correct a questionable answer key. The correction creates a new version.
7. Change the cutoff or another setting and run again. In **Experiments**, select a baseline and candidate. The report pairs identical questions, categories, expected IDs, required steps and reference answers. It excludes changed test content and rejects incompatible source snapshots or label groups. A changed rationale alone preserves the scoring identity. A regression is a previously completed task that now fails.

## Compare project agents and the Ask chain

Select **Project agents** and include the chain under **Configure** to evaluate the same selected questions and frozen sources through both engines. By default, the chain runs once per question with the first requested retrieval method. Automatic routing maps to hybrid search for the chain. Both engines share the cutoff, score floor and evidence settings. The chain offers up to three numbered passages. Agent tool order and graph depth are agent settings. Each chain invocation includes its own retrieval setup in the reported time.

To evaluate a chain you edited, open **Builder → Chains** and choose **Use in Evaluate**. The draft keeps its own retrieval method, cutoff, ordered filters, passage count and response template. Trial notes are excluded to keep the sources frozen. The chain writer uses your project assignment. **Configure → Use evaluation defaults** replaces the draft with the standard comparison chain. Choosing **Offline** also disables the draft’s local neural retrieval and query expansion.

To evaluate the project agents’ workflow, go to **Builder → Workflows → Project agents** and choose **Apply & evaluate**. Check the retrieval methods in **Configure**. A specific method becomes the only selected method. Auto routing retains the current comparison methods that are compatible with the selected steps.

In the evaluation request, keep retrieval methods in `modes` and set `chain` to `true`. The optional `chain_config` field accepts the Builder chain settings with an empty trial note. The report appends a method named `chain`. Its rows include real execution spans, ranked and offered documents, final citations, usage and cost. The displayed case record is separate from the numbered passages used to score claims. Planning stays blank because the chain follows a fixed sequence. Explicit tool requirements are checked against observed operations. Agent-specific steps without a chain equivalent remain unmet.

Leave `chain_profile` empty to use the extractive chain writer. To enable the chain writer, set `chain_profile` to its configured profile ID. `config.model` controls the agent roles independently. Adding the chain to four questions with two retrieval methods produces eight project-agent executions and four chain executions.

In **Experiments**, open any changed outcome to see both traces. Each shows the ranked, offered and cited IDs, the answer, timing and steps from the saved run. The cost per pass divides the recorded chat API cost of **all** questions, including failures, by the number that passed. A dash means no passes, incomplete pricing or a historical result without the metric. Local hardware and electricity are excluded. Comparisons use the paired questions only.

## Inputs and storage

The offline generator proposes up to 80 unique cases. The same source snapshot, seed, count and generator version reproduce its selection. Older saved suites keep the actual questions. Use up to 12 UTF-8 text, Markdown, CSV or simple text PDF files, each at most 5 MB, with 100,000 text characters total. CSV is read as text. The reader has no OCR. It cannot decode arbitrary PDF fonts, encrypted files or scanned pages. Long files become separate evidence passages.

**Import labels** accepts an array of objects or the cases in an exported suite. Use the IDs shown under **Inspect all sources**. Imports start in a separate draft suite using the selected source snapshot. **Export report** includes the frozen documents, labels, configuration, observed outputs and timings. Use only synthetic data. The SQLite journal keeps historical text and review names on this machine. Session and project keys isolate the views in the app. Anyone with access to the database file can read its data.

## Reproducible example

```pycon
>>> from calder.datasets import generate
>>> from calder.experiments import run_experiment, compare
>>> from calder.suites import checked_cases
>>> documents = [{"id":"N", "title":"Delivery", "text":"North River opens on Monday."},
...              {"id":"S", "title":"Purchasing", "text":"A replacement pump costs $380."}]
>>> cases = checked_cases(generate(documents, count=6, seed=45), documents)
>>> snapshot = {"docs":documents, "facts":"", "checks":[]}
>>> run = run_experiment(snapshot, cases, {"modes":["lexical","hybrid"], "config":{"limit":1}})
>>> before, after = run["methods"]
>>> result = compare(before, after)
>>> result["pairs"] == len(cases)
True
>>> paired = run_experiment(snapshot, cases, {"chain":True, "modes":["hybrid"]})
>>> [method["mode"] for method in paired["methods"]]
['hybrid', 'chain']
>>> compare(*paired["methods"])["pairs"] == len(cases)
True

```

## How to read the scores

| Measure | Interpretation |
| --- | --- |
| Precision, recall, MRR | For positive cases, relevant hits divided by the requested cutoff, relevant hits divided by the number expected, and reciprocal rank of the first relevant hit. A miss contributes zero. |
| Abstention | Fraction of negative cases returning zero passages. A later refusal by the writer is a separate event. |
| Faithfulness and contradictions | Fraction of claims supported by a citation, and fraction of comparable claims with detected conflicts. A missing citation can fail support without proving a contradiction. Lower contradiction rates are better. |
| Relevance and completeness | Claim overlap with the question or reference, and coverage of required citations capped by supported reference-term coverage. Absent measurements remain blank. |
| Plan checks, tools, retries | Observed trace order and consistency, fraction of required steps seen, and total alternate searches or draft repairs. |
| Completion | A valid trace with required steps, all expected sources supporting claims, a supported answer with relevant content, no detected reference conflict and at least 80% reference coverage if supplied. A negative test requires abstention. |
| Latency | p95 of complete agent executions including retrieval and writing. Index setup is timed separately. Evaluation and network round trips are excluded from the reported agent duration except calls to assigned models. |

The answer judge uses inspectable language rules. It can miss subtle contradictions and flag valid paraphrases. The contradiction signal is one proxy for hallucinations. Average metrics omit unavailable values. Select a case in **Results**, then open **Claim checker** to test its answer against the frozen sources offered for that case. You can also select a saved agent answer. The checker looks for citation, overlap, numeric and negation issues. Edits here leave the saved answer intact.

Completion intervals use the 95% Wilson method. Comparisons report a two-sided exact McNemar test for paired outcomes and a seeded 2,000-draw paired bootstrap interval for the completion difference. With no discordance or just one pair, the interval is suppressed. Questions derived from the same documents can be correlated. Small or synthetic samples can make generalization estimates unreliable.

## Check actual model use

Choose **Stop** to finish the current check and keep the completed results. Partial reports show how many checks ran out of the planned total.

The settings above the results describe the next run. A saved report keeps its own execution settings and usage. A completion score measures how many cases passed the checks. Even a score of 100% can come from a fully offline run. Check recorded calls, token counts and estimated API costs in the report to see what ran.

A suite can contain up to 200 questions. For example, 120 questions across four retrieval methods produce 480 executions. One execution can make several model calls, or none if a required record is missing. Start with a small range to estimate time and cost. Remote inference requires confirmation and may incur charges. Account quotas still apply.
