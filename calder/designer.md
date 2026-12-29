# Investigate a question with an evidence graph

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → Builder → Workflows → Evidence graph

An **evidence graph** is a workflow for answering a question. Each card is a step. The lines show which results a step needs before it can run. Two investigators can search at the same time. A mediator combines their findings before a writer drafts the answer and a reviewer checks it.

Use the [knowledge graph](knowledge.md) to explore connections between records. Choose [team workflows](teams.md) to coordinate your own agents, repeat steps or pause for a person. The evidence graph can investigate records, but it cannot approve or post transactions.

## Follow the execution

1. In **Builder → Workflows → Evidence graph**, select **Project records** for RevenueGuard. Leave the starting graph in place.
2. Check the models listed above the question. New graphs use the project’s coordinator, writer and reviewer. Open **Run settings** to change them. Choose offline roles for a first run without chat calls.
3. Ask *What document must be on file to waive the installation fee at Hotel 12?* Select **Run workflow**. On the sample records, look for a citation to `W12` and the requirement for a **countersigned amendment**. The rule alone does not prove that this customer supplied one.
4. Under **Graph**, select **Messages**. Follow the supervisor’s assignments, the case reader, memory lookup, competing proposals and any requests for another search. Pick a card and open **Output** to inspect what that step returned.
5. Check the writer’s citations and the reviewer’s decision. The panel below the graph shows recorded model inputs, visible responses and tool results. Use **Inspect trace** for the [full sequence](../docs/viewer.md).

## Change one setting and compare

**Save version** preserves the graph and its settings. You can select a version beside the workflow name and open it in **Playground** or **Evaluate**. Save edits before switching views.

| Goal | What to do |
| --- | --- |
| See how far the search should look | In **Run settings**, change the search cutoff or graph hops. A hop follows one relationship to a neighboring record. |
| Test a model or writing instruction | Edit the profile, prompt or temperature in **Run settings**. Check the time and cost limits before running. |
| Hold the records and question constant | Select **Compare with last run** in **Run settings** after changing the graph, model or prompt. |
| Try one step again | Reopen the saved run in **Experiments**. Select a card, open **Node** and choose **Rerun from here**. Calder reuses completed upstream results and executes the remaining steps on the original records. Leave the graph unchanged for this operation. |

Every new execution can incur charges. To compare a saved version across many questions, use the [Evaluation lab](experiments.md).

## Edit the graph

Drag a card or focus it and use the arrow keys. Select an output dot, then choose the destination. Use **Disconnect** on the destination to remove an input. Choose a specialist in the toolbar and select **+ Add**. New specialists receive the original plan and send proposals to the mediator.

If the graph cannot run, check for duplicate connections, loops and branches that lead nowhere. Keep one supervisor, one mediator, one writer and one reviewer, with at least one research or graph specialist. Every answer must reach final review. The server accepts registered Python tools only.

## How Calder makes decisions

- A coordinator model can propose up to three searches and select a search method. The offline policy uses record identifiers, relationship terms and punctuation. The scheduler can run independent cards on up to four threads.
- The mediator combines ranked sources. Missing coverage, disagreement or a failed specialist can trigger another search. A failed review can trigger one revision and another check. If the answer still fails, Calder withholds it.
- **Helpful** and **Unhelpful** store one rating per run. Related ratings help recommend a search method and rank eligible sources for later questions. Explicit search instructions take priority.
- **Prefer positively rated local models** allows a local role to switch among configured local profiles based on project ratings, then measured response time. The system credits every participating role with the run’s rating. Offline and remote assignments stay fixed. Feedback trains a small routing model while leaving the language model unchanged.

## Memory and connected records

In [Memory](memory.md), save, correct or retire notes. Use **Explorer** to search active notes or inspect an earlier revision. Optional semantic search stores numeric representations of notes by version and local model. The view reads up to 500 journal events and displays up to 100 active notes.

Calder looks for names in the text and flags possible conflicts when shared names or source IDs coincide with different numbers or negation. Treat confidence as a sorting aid. Consolidation saves a separate summary drawn from the notes with their IDs. Earlier versions remain available.

In the five-app suite, **Rollout → Investigate rollout** captures the current revision of the shared case. Each individual app keeps its own records. You can also select the [Vector library](library.md) or an authorized read-only connector. Snapshots include source text. Use synthetic records.

## Operational boundaries

Interactive workflows run on the Studio server. It checks elapsed time between actions and applies a timeout to chat requests. A tool already running can exceed the time limit. For queued offline investigations, use **Settings → Operations** and a [background worker](operations.md).

Before a chat request, Calder reserves an estimate based on UTF-8 input size and the maximum output. It then uses reported tokens and configured prices where available. Remote profiles require prices for evidence graphs. Actual bills may differ. [Neural retrieval](evidence.md) calls are separate from chat usage and count toward account call quotas when authentication is enabled.
