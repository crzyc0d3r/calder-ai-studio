# Agents, team workflows and live activity

New agents and both specialists in the starter team use the project writer by default. Check the model shown above the editor. A saved agent keeps its model, and a team keeps the exact agent versions assigned to its steps. Select a saved agent or team and choose **Open in Playground** or **Evaluate** to open it there. Save any changes first. See [Evaluation lab](experiments.md#choose-what-to-evaluate) for limits on tools and steps in frozen suites.

## Try a team in five minutes

1. Open **Builder → Agents**. Name a new agent and select a model. In **Prompts**, set responsibilities and writing instructions. In **Tools**, select the permitted sources and arrange their call order. These tabs edit the same agent draft. **Save agent** creates an immutable version. **Use in a workflow** places that exact version in a new graph. Return to the builder to add another agent. The version suffix distinguishes saved copies.
2. Choose **Builder → Workflows → Team workflows → New**. **Create starter team** saves two specialists and opens a working example. The first step delegates by role and keywords. A branch checks for a supported answer. When evidence is missing, a review pauses the run and asks whether to call the other specialist. Frozen suites cannot pause for this review. To evaluate a specialist independently, select the saved agent in **Agent builder** and choose **Evaluate**.
3. Run a question about an existing record. Open the execution steps to see tool durations, retrieved IDs, delegation scores and branch decisions. In RevenueGuard, compare `What is the installation fee for WO-811?` and `What is the installation fee for WO-899?`. In Atlas, try `How many projectors are ready at Harbor Depot?`.
4. Select **Save version**. Start a second workflow with **Subteam**, choose the saved version, and add a **Review** or **Wait**. Select a node to change its destinations. The first step is always the entry point. A branch may revisit an earlier step. The visit count condition can terminate a retry loop. **Finish** returns to the calling team or closes the top-level run.
5. Open **Observability → Live monitor** in another tab of the same browser and project. Start a local model run to watch visible output. Choose a time period and inspect step counts, p95 execution time, token use, prices or failures. The model may return all text at once. Only the last 1,800 visible characters are shown in flight. Signed-in users receive event counts and timing only.

## What an agent can use

The offline writer selects sentences from the allowed records. A configured chat writer receives the agent role, personality and instructions, the question, any review guidance, the previous answer and numbered records. The checker tests individual claims for citation support before handing off the answer. These checks do not establish truth. An agent has no tool for executing business decisions.

| Control | Effect |
| --- | --- |
| Document and graph search | Rank the frozen records, optionally restricting them to records containing a term. |
| Case summary | Read calculated case facts. Not available to document-restricted accounts. |
| Project memory | Recall relevant notes when the step starts, subject to current grants. |
| MCP tool | Invoke one approved, read-only server tool with validated JSON arguments. |
| Delegate | Score each selected agent by keyword overlap with the question and review guidance, weighted three to one over role and name matches. Ties choose the first candidate. |
| Branch | Check support, lack of support, a phrase in the original question, source count or number of visits to this branch. |
| Review | Pause for the run owner to choose a path and provide guidance. Only the connected business application can authorize a transaction. |

To try MCP, follow the [local server guide](operations.md). Enable **MCP tool**, choose **Discover MCP tools**, select `shipment_lookup` and set the arguments to `{"order":"SO-318"}`. Use `"{{question}}"` in a top-level argument to pass the complete question. The sample tool reads synthetic records. Endpoint addresses and credentials stay on the server.

## Sources, state and limits

**Project records** reads a fresh project snapshot. **Vector library** uses the [versioned index](library.md). **Connected rollout** is available with all five products and full access. A server-configured read-only connector appears if permitted. Each run freezes the selected source and referenced agent and team versions. Memory and MCP results are live when called. Changing a model destination, pricing configuration or MCP server invalidates the corresponding active runs.

Each application process starts a local scheduler. It persists progress on every step. A closed browser does not cancel work. Sleeping runs can resume after server restarts. If the server crashes during a step, its lease expires after four minutes and the run stops to avoid repeating a potentially billed call. Cancelling prevents another handoff. An in-flight model call can still complete and incur charges. Use the run selector to reopen active or earlier executions. A review decision includes the exact checkpoint number to prevent repeated decisions.

The scheduler supports up to twelve active runs per account, 24 nodes per graph, four levels of teams and 60 step visits per top-level run. A subteam also enforces its own visit limit across calls. A delay can be one second through one day. Each run reserves up to eight chat calls, 64,000 tokens and one US dollar of API charges at configured rates. Remote models require confirmation before execution. The scheduler uses conservative token estimates for admission and provider-reported usage where available. Local hardware costs are excluded. The [distributed workers](operations.md) handle separately queued offline investigations.

The live monitor measures Studio requests and individual team steps separately. One multi-step team can produce several measurements. P95 uses the nearest rank. First output measures elapsed time to the first observed visible chunk, including retrieval. The usage journal covers charged model calls, including historical runs from before activity tracking began. A failed retrieval or abstention can complete normally. Use **Evaluate** to measure answer quality.

Run `python -B -S -m unittest test_teams test_cluster` for isolated scheduler, tool and broker tests.
