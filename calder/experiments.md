# Evaluation lab

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → Evaluate

**Did a change improve the answers?** Run the same questions against the same records twice. Change one setting between runs. Then open the individual answers that changed.

A **suite** is a saved set of questions and a copy of the records at that moment. A **label** tells Calder which documents a good answer needs, what the answer should say and, optionally, which steps must run. Calder checks the label after the run. The search and writing prompts never see the answer key.

## Try a comparison without a model

This exercise shows how a search can return a relevant document and still miss two parts of a question. Use the sample RevenueGuard project and its original records.

1. In **Evaluate**, select **Create suite**. Choose **All current project records and documents** and **Generate draft**. Save any earlier unsaved work first.
2. Under **Test cases → Import labels**, choose [revenueguard.json](../docs/diagnostics/revenueguard.json) from the repository’s `docs/diagnostics` folder. Enter an import author and select **Import as drafts**. You should see six questions in a separate suite.
3. Choose **Project agents** under **Agent or team** and **Offline** under **Inference**. In **Configure**, select only **Hybrid**, leave **Include the product Ask chain** unchecked and choose **Apply settings**. Use the whole suite for this example.
4. Set **Top** to **3** and choose **Preview draft**. This lets the agent retrieve up to three results. Repeat with **Top** set to **1**.
5. Open **Experiments**. Choose the Hybrid run at 3 as **Baseline** and the Hybrid run at 1 as **Candidate**. Select **Compare**. Expand a changed outcome to compare its answers, sources, steps and timings. You can also open either report in **Experiment history** to inspect all results.

Look at the final question about installation fees, the Hotel 12 waiver and partial receipts. It needs three documents. `MSA` gives the fee, `W12` explains the exception and `CASH` covers receipts. On the original records, Hybrid with **Top 3** finds all three. **Top 1** returns only `W12`, so precision is 100% but recall is only 33%. Two thirds of the required evidence is missing.

These six labels are practice material. They list document IDs and omit reference answers. The preview measures **agreement with a draft**. Follow the review steps below before relying on the scores.

[BidForge questions](../docs/diagnostics/bidforge.json) · [SupplyPilot questions](../docs/diagnostics/supplypilot.json) · [FieldSense questions](../docs/diagnostics/fieldsense.json) · [InvoiceIQ questions](../docs/diagnostics/invoiceiq.json)

## Review a label before scoring it

1. Open **Test cases** and choose **Check first**. This filter highlights possible mismatches between the reference and the sources, other plausible sources, questions requiring multiple documents and questions that should go unanswered. The filter never approves a label. Review the remaining questions too.
2. Select the question and expand its sources. Could a person answer **every part** from those records? If several interpretations are reasonable, narrow the wording. For example, replace “What about acceptance?” with “What must happen before Calder Coffee can bill an installation?”
3. Select **Edit label**. For an answerable question, select the required documents and add a concise **Reference answer** with the relevant conditions. For the first RevenueGuard question, check `W12` for the countersigned amendment. For an unanswerable question, check **Inspect all … sources** first, then clear both the document selection and the reference. An empty `expected` list means the evaluator should count withholding an answer as the correct outcome.
4. Enter the label author and choose **Save new version**. Have a different reviewer check the sources and use **Review & approve → Approve label**. Calder records the reviewer’s name and time. Names are self-reported. Editing a label clears its approval. Unchanged labels keep theirs and previous versions remain available.
5. After the first approval, **Reviewed labels** is the default for **Run evaluation**. The case list may still show the next draft to review. Check the label group and count above the run button. With one approved question, only that question runs in the reviewed group.

Use **Save & preview** for an unsaved draft or **Preview draft** for a saved one. Draft reports and comparisons carry `provisional: true`. Keep some independently reviewed questions separate from the questions you used to tune the system.

## Choose what to evaluate

Select **Agent or team** above the run button. You can also open **Builder → Versions**, choose a saved version and select **Evaluate**. Confirm the target and version before starting.

| Target | What runs for each question |
| --- | --- |
| Project agents | One execution for each selected search method. BM25, Dense, Hybrid and GraphRAG are [ways of finding evidence](retrieval.md). |
| [Saved agent](teams.md) | One execution using the saved instructions, model and tools. |
| [Saved team workflow](teams.md) | One execution using its own routing and assigned agent versions. |
| [Saved evidence graph](designer.md) | One execution with the saved models and search settings. Its memory branch receives no personal notes or learned routes. |

Tests use a fixed copy of the records and leave live investigations and business records unchanged. Private memory, calls to external MCP tools, timed waits and human decisions cannot be reproduced from that copy. If a workflow requires them, save a separate version that can run using only the supplied records.

Use **Configure → Start at question** and **How many questions** to try a small range within the selected label group. Project agents also let you set the search methods, minimum score, graph hops and workflow order. To test a custom project workflow, use **Builder → Workflows → Project agents → Apply & evaluate**. A specific method becomes the only selection. Auto routing keeps compatible methods.

## Check actual model use

**The settings describe the next run. The report tells you what actually happened.** Open **Results** and check model calls, tokens and estimated charges. A score of 100% is possible with zero model calls. Missing evidence can stop a run before the writer gets a chance to answer.

For **Project agents**, choose **Inference**. The selection carries over to later runs.

- **Project models** uses the assignments in **Settings → Models**. It is the default when the coordinator, writer or reviewer has an assigned model. The product Ask chain uses the separate chain writer, even when the three agent roles run offline.
- A specific profile assigns that model to all three agent roles and the chain writer if included.
- **Offline** uses rules and source excerpts for both paths. It also turns off local neural retrieval, model-based query expansion and neural reranking for the comparison.

A saved agent, team or graph keeps its own settings. To change them, edit and save a new version in Builder.

**Estimate the workload.** A suite can hold up to 200 questions. A 120-question suite from **Stress tests** with misleading premises, conflicting instructions, linked records and missing facts creates 480 executions across four methods. Each may make zero, one or several calls. Check the count before starting. Your [configured private LM Studio server](../docs/calder.md#use-lm-studio-on-another-computer) can run without another prompt. Other remote providers require confirmation and may charge for usage. Account quotas still apply. Choose **Stop** to finish the current check and retain completed results. A partial report shows how many checks ran.

## Compare project agents and the Ask chain

Under **Configure**, enable **Include the product Ask chain**. For four questions and two search methods, Calder runs eight agent checks and four chain checks. Both see the same questions and documents.

- **Default chain.** Uses the first requested search method, or Hybrid for automatic routing. The chain shares the cutoff, score floor and evidence settings. Agent tool order and graph depth apply to the agents. The chain includes its own search setup in its execution time.
- **Your own chain.** In [Builder → Chains](../docs/chains.md), select **Use in Evaluate**. The draft keeps its search method, cutoff, ordered filters, passage limit and template. Trial notes stay out of the test. Select **Configure → Use evaluation defaults** to switch back.
- **Missing a second source?** New chains offer up to three numbered passages. For an older preset, open **Compose the answer → Max passages for the writer** and choose three. Filters, search limits and the space available for evidence can reduce the count. Check the passages actually offered to the writer in the trace.

## Investigate a failed answer

In **Results**, select a method and filter for failures. Read the question before looking at the score.

| What you see | What to check next |
| --- | --- |
| A required source is missing from the ranked results | Try another search method or raise **Top**. |
| Search found the document but the writer never received it | Check filters, passage limits and the [evidence budget](evidence.md). |
| The right sources were offered, but the answer missed a condition | Check the individual claims, citations and trace. A true quote can still leave the question unanswered. |
| The expected answer looks wrong | Select **Inspect this label**. A correction creates a new version and leaves the original report intact. |
| A provider request failed | Check the model configuration and the failed step. An execution error needs separate investigation from an incorrect answer. |

Choose **Check this answer** or open **Claim checker** with an evaluated result or saved agent answer. Change one number in the working copy and choose **Check claims**. The checker flags missing references, unsupported numbers, weak word overlap and possible changes in negation. For evaluated answers it uses the frozen documents in citation order. Edits leave the saved answer intact.

## How to read the scores

| Measure | Meaning |
| --- | --- |
| Precision | Relevant results divided by the requested cutoff. Empty slots count. |
| Recall | Fraction of expected documents retrieved. |
| Mean reciprocal rank (MRR) | Average credit for the first relevant result. First place earns 1, second earns ½ and a miss earns 0. These three search measures use answerable questions. |
| Abstention | Fraction of unanswerable questions where Calder withheld an answer, even if search found related passages. Older reports counted only empty retrieval. Rerun the same labels to compare versions. |
| Faithfulness and contradictions | Fraction of claims supported by a citation and fraction of comparable claims with detected conflicts. A missing citation can fail support without proving a contradiction. Lower contradiction rates are better. |
| Relevance and completeness | Each claim must address the question or reference. An accurate quote about a different customer can pass the citation check and fail relevance. Completeness takes the lower of required citation coverage and supported reference coverage. For a fill-in question with one clear missing value, each expected source must support that value. |
| Plan checks, tools and retries | Whether steps ran in a valid order, the fraction of required steps seen and the number of alternate searches or repairs. |
| Completion | An answerable case needs a valid run, required steps, supporting citations from all expected sources, relevant supported claims, no detected reference conflict and at least 80% reference coverage when supplied. Missing requested details can still fail. An unanswerable case requires abstention. |
| Latency | The p95 is the time within which about 95% of executions finished. Agent time includes retrieval, writing and assigned model calls. It excludes scoring and other network round trips. Index setup is measured separately. |

A dash means the metric was unavailable or did not apply. Averages omit those values. **Cost per pass** divides the total recorded chat API cost, including failures, by the number of passes. No passes, missing prices or an older report can leave this blank. Local hardware and electricity are excluded.

The judge uses language rules. It can miss subtle conflicts and reject valid paraphrases. Contradictions are one warning sign of an invented claim. Check the sources before drawing conclusions.

## Inputs and storage

**Create suite** can use the whole project, the current agent’s sources or a saved investigation, or uploaded files alone. Whole-project records can include individual sites or carrier quotes that a single agent question did not need. Add up to 12 UTF-8 text, Markdown, CSV or text-based PDF files, at most 5 MB each and 100,000 text characters combined. Calder reads CSV as text and splits long files into passages. Scans need text recognition first. Encrypted PDFs and some fonts are unsupported.

The offline generator proposes up to 80 distinct questions. The same records, seed, count and generator version reproduce the selection. Saved suites retain their questions. **Import labels** accepts an array of cases or an exported suite. Match document IDs to the selected collection. Imports start in a separate draft suite.

**Export report** includes frozen text, labels, settings, answers and timings. PostgreSQL retains historical text and reviewer names. Sessions and projects separate the views in the app. Use synthetic data and restrict access to the database and exports.

## Comparison details for analysts

A regression is a task that passed before and now fails. Comparisons require matching source snapshots and label groups. They pair only unchanged questions, categories, expected IDs, required steps and reference answers. Changing the rationale alone preserves the scoring identity. Statistics use paired cases only.

Completion intervals use the 95% Wilson method. Comparisons use a two-sided exact McNemar test and a seeded 2,000-draw paired bootstrap interval for the difference in completion. With only one pair or no differing outcomes, Calder omits the interval. Questions based on the same documents can be related. Small synthetic samples are weak evidence about performance on other records.

## Reproducible example

Run this in a Python shell from the repository root after setup. It compares two retrieval methods, then compares Hybrid with the chain. Both comparisons should pair every question.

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

For programmatic runs, pass retrieval methods in `modes` and set `chain` to `true`. The optional `chain_config` accepts Builder settings with an empty trial note. Set `chain_profile` to a configured profile ID or leave it empty for excerpts. `config.model` controls the agent roles separately.

The extra `chain` method records step timings, ranked and offered documents, citations, usage and cost. The separate case record stays outside the numbered evidence used to score claims. Planning is blank for a fixed sequence. Required steps are checked against observed operations. A requirement specific to agents can therefore fail for the chain.
