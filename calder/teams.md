# Build an agent and a team workflow

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · SupplyPilot → Builder → Agents

An **agent** is a specialist with a job, a set of tools and a way to write its answer. A **team workflow** decides who handles a question, when another specialist should help and when to ask a person. Try one agent first. Add a team when you need a handoff.

## Build a specialist

1. In **SupplyPilot → Builder → Agents**, choose **+ New** and name the agent *Delivery terms analyst*. Under **Responsibilities**, enter *Check delivery deadlines and freight charges.* Add *freight, deadline, delivery* as **Delegation keywords**.
2. Choose **Writer**. New agents inherit the project writer. **Offline · extract passages** returns relevant sentences without using a language model. To have a model follow your writing instructions, choose a [configured model](../README.md#using-a-language-model).
3. Choose **Edit tools**. Enable only **Document search** so you can see what one tool returns. The **Tools** and **Prompts** tabs edit the same draft as **Agents**.
4. In **Prompts**, enter *Compare the quoted arrival times with the contract deadline. Cite the supporting rate sheet. If no quote meets the deadline, say so.* Review **Agent prompt preview** and choose **Save agent**.
5. In **Builder → Versions**, select the saved agent and choose **Open in Playground**. Ask *How much does the East Bay express cost?* Choose **Run agent**. On the original records, check for **\$275** in the answer and open its citation. Inspect the recorded model calls. The offline writer uses none.
6. To try the saved version in **Ask agent**, open the same project’s app in that tab. For several test questions, select **Evaluate** from **Versions**. Confirm the version under **Agent or team** and use **Configure** to start with one question.

Saving creates a version with its own writer and tools. To change it, reopen the agent and choose **Save new version**. Existing team steps keep their original versions. Update each step that should use the new one. The short ID beside the name distinguishes versions. **Use in a workflow** places the saved version into a new workflow.

## Try a team in five minutes

1. Open **RevenueGuard → Builder → Workflows → Team workflows**. Choose **+ New** if a workflow is open, then **Create starter team**. This saves two specialists with the project writer and opens the *Evidence handoff* workflow.
2. Select **Project records**. Ask *What is the installation fee for WO-811?* and choose **Run team**. In **Team activity**, inspect the delegation scores, tool durations, returned records and branch decision. The sample order should show \$1,200 proposed.
3. Repeat with `WO-899`. This order is missing. If the first agent cannot support an answer, the workflow pauses at **Try a second specialist?** Choose **Yes · continue** to ask the relationship analyst or **No · alternate path** to finish. The team should never invent a charge. A review here controls which step runs next. Only the business app can authorize a transaction.
4. Choose **Save version**. Start another workflow and add **+ Subteam** to reuse that exact version. Add a **Review** or **Wait** and select each step to set its destination.

The first step is always the entry point. **Finish** returns to the calling team or closes the top-level run. A branch can point back to an earlier step. Use a visit count to stop retries. In the standalone Atlas project, try *How many projectors are ready at Harbor Depot?*

**Why can’t I evaluate the starter team?** Its human review requires a live decision. Evaluate the saved agents separately or save a workflow without reviews, waits, live memory or external tools. See [Choose what to evaluate](experiments.md#choose-what-to-evaluate).

## What an agent can use

The writer receives up to ten unique sources from the selected tools, in call order. A chat writer also receives the role, personality, instructions, question, review guidance and previous answer. Calder checks cited claims and whether the answer addresses the question before handing it on. These checks can miss errors. Agents have no tool for executing business decisions.

| Tool or step | What it does |
| --- | --- |
| Document search or Graph search | Rank the captured records. You can limit the search to records containing a term. |
| Case summary | Read calculated facts. Accounts restricted to specific documents cannot use it. |
| Project memory | Recall related notes the account can access when the step begins. |
| MCP tool | Call an approved, read-only external tool using validated JSON arguments. |
| Delegate | Choose among agents using the question and review guidance. Keyword matches weigh three times as much as role and name matches. The first candidate wins a tie. |
| Branch | Check whether the answer has support, whether the question contains a phrase, how many sources were found or how often the step ran. |
| Review | Pause so the owner can choose a path and give guidance. |

For an optional connector example, follow the [read-only MCP setup](operations.md#try-read-only-mcp-tools). Enable **MCP tool**, select **Discover MCP tools**, choose `shipment_lookup` and enter `{"order":"SO-318"}`. Use `"{{question}}"` as a top-level argument value to pass the complete question. The example reads synthetic records. Credentials and endpoint addresses stay on the server.

## Watch a run

Open **Observability → Live monitor** in a second tab of the same browser and project. Start a local model run. The live view shows up to the last 1,800 visible characters. Some models return all text at once. Signed-in users see event counts and timing only.

Choose a time period to check steps, failures, tokens, cost and speed. Studio requests and individual team steps count separately. One team run can produce many measurements. **First output** includes search time before the first visible response. **p95** uses the nearest rank for the time within which about 95% of measurements finished. The usage journal also includes charged calls from before activity tracking began. A search can complete without finding an answer. Use **Evaluate** to measure quality.

## Sources, state and limits

- **Records.** Choose fresh **Project records**, the [Vector library](library.md), **Connected rollout** with full five-app access or a permitted read-only connector. A run keeps its source snapshot and exact team and agent versions. Memory and MCP results are live when called. Changing a model destination, prices or MCP server invalidates affected active runs.
- **Resume or cancel.** Each application process starts a local scheduler that saves every step. Closing a browser leaves work running. Open **Team activity** to select an active or past run. **Cancel run** prevents the next handoff. A model call in progress can finish and incur charges.
- **Recovery.** Sleeping runs can resume after a restart. A crash during a step stops the run when its four-minute lease expires, avoiding a repeated paid call. Each review includes the exact checkpoint number to prevent duplicate decisions.
- **Workflow limits.** Each account can have 12 active runs. A graph has up to 24 steps. Teams can nest four levels deep. The top-level run allows 60 step visits. A subteam also enforces its own visit limit across calls. Waits range from one second to one day.
- **Model limits.** Each run reserves up to eight chat calls, 64,000 tokens and USD 1 in API charges at configured prices. Your [configured private LM Studio server](../docs/calder.md#use-lm-studio-on-another-computer) can run without another prompt. A team using any other remote provider still requires confirmation. The scheduler uses conservative estimates before a call and reported usage when available. Local hardware costs are excluded.

[Distributed workers](operations.md#distribute-investigations) handle separately queued offline investigations. Developers can run `python -B -m unittest test_teams test_cluster` for isolated scheduler, tool and broker tests.
